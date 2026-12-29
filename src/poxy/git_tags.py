#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
The multi-version mode (--git-tags).
"""

import argparse
import concurrent.futures as futures
import html
import shutil
import signal
import threading

from colorama import Fore, Style

from .config import CONFIG_CANDIDATES, Warnings
from .project import thread_count
from .utils import *
from .workers import start_worker, worker_command

# =======================================================================================================================
# git
# =======================================================================================================================


def run_git(*args, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([r'git', *[str(a) for a in args]], capture_output=True, cwd=str(cwd), encoding='utf-8')


def git(*args, cwd: Path) -> str:
    result = run_git(*args, cwd=cwd)
    if result.returncode:
        command = ' '.join([str(a) for a in args])
        raise Error(rf"'git {command}' failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def warn(message: str):
    print(rf'{Style.BRIGHT}{Fore.YELLOW}warning:{Style.RESET_ALL} {message}', file=sys.stderr, flush=True)


# =======================================================================================================================
# version selection
# =======================================================================================================================


class Version:
    def __init__(self, name: str, number: typing.Optional[tuple] = None, commit: str = ''):
        """number: None for the default branch"""
        self.name = name  # tag or branch
        self.number = number
        self.commit = commit

    @property
    def is_head(self) -> bool:
        return self.number is None

    @property
    def label(self) -> str:
        return r'HEAD' if self.is_head else self.name


def parse_version(text: str) -> typing.Optional[tuple]:
    m = re.fullmatch(r'[vV]?([0-9]+)(?:[.]([0-9]+))?(?:[.]([0-9]+))?(?:[.]([0-9]+))?', text)
    return tuple([int(g or 0) for g in m.groups()]) if m else None


def filter_versions(
    versions: typing.Sequence[Version], squash_patches: bool, min_version: typing.Optional[str]
) -> list[Version]:
    """versions: the default branch, then the tags with the newest first"""
    versions = list(versions)
    if squash_patches:
        newest = {}
        for version in versions:
            newest.setdefault(version.number and version.number[:2], version)
        versions = list(newest.values())
    if min_version is None:
        return versions
    min_version = re.sub(r'\s+', '', str(min_version))
    min_number = parse_version(min_version)
    if min_number:
        return [v for v in versions if v.number is None or v.number >= min_number]
    if re.fullmatch(r'-0*[1-9][0-9]*', min_version):
        return versions[: -int(min_version)]
    raise Error(r'min-version: expected semver tag or negative integer')


def has_origin(repo: Path) -> bool:
    return r'origin' in git('remote', cwd=repo).split()


def find_default_branch(repo: Path) -> str:
    if not has_origin(repo):
        return git('rev-parse', '--abbrev-ref', 'HEAD', cwd=repo)
    ref = run_git('symbolic-ref', '--short', 'refs/remotes/origin/HEAD', cwd=repo).stdout.strip()
    if ref:
        return ref[len(r'origin/') :]
    # some clones do not have origin/HEAD, e.g. those made by actions/checkout
    remote_head = run_git('ls-remote', '--symref', 'origin', 'HEAD', cwd=repo).stdout
    m = re.search(r'^ref: refs/heads/(\S+)\s+HEAD$', remote_head, flags=re.M)
    if not m:
        raise Error(r"could not find the default branch of 'origin'")
    return m[1]


def find_head_commit(repo: Path, branch: str) -> str:
    """The commit of the local branch if that has everything the remote one has, otherwise that of the remote one."""

    def commit_of(ref: str) -> str:
        return run_git('rev-parse', '--verify', '--quiet', rf'{ref}^{{commit}}', cwd=repo).stdout.strip()

    def contains(descendant: str, ancestor: str) -> bool:
        return run_git('merge-base', '--is-ancestor', ancestor, descendant, cwd=repo).returncode == 0

    local = commit_of(rf'refs/heads/{branch}')
    remote = commit_of(rf'refs/remotes/origin/{branch}')
    if not local or not remote:
        return local or remote or git('rev-parse', 'HEAD', cwd=repo)
    if contains(local, remote):
        return local
    if not contains(remote, local):
        warn(rf"'{branch}' has diverged from 'origin/{branch}'; using 'origin/{branch}'")
    return remote


def find_versions(repo: Path, squash_patches: bool, min_version: typing.Optional[str]) -> list[Version]:
    tags = [(tag, parse_version(tag)) for tag in git('tag', cwd=repo).splitlines()]
    tags = [Version(tag, number) for tag, number in tags if number]
    # some projects move the tag v1 to each new 1.x release, so v1.0.0 is the better one for 1.0.0
    tags.sort(key=lambda v: (v.number, v.name.count(r'.')), reverse=True)
    versions = filter_versions([Version(find_default_branch(repo)), *tags], squash_patches, min_version)
    for version in versions:
        if version.is_head:
            version.commit = find_head_commit(repo, version.name)
        else:
            version.commit = git('rev-parse', rf'refs/tags/{version.name}^{{commit}}', cwd=repo)
    return versions


def config_candidates(config: Path, repo: Path) -> list[Path]:
    """The paths to try for the config of an older version, relative to the root of the repository."""
    usual = [Path(c) for c in CONFIG_CANDIDATES]
    path = config.relative_to(repo)
    current = [path / c for c in usual] if config.is_dir() else [path]
    # when the config is somewhere else, one at a usual path can belong to a different project
    return current if set(current).isdisjoint(usual) else [*current, *usual]


# =======================================================================================================================
# building
# =======================================================================================================================


def kill_process_tree(process: subprocess.Popen):
    if process.poll() is not None:
        return
    if sys.platform == 'win32':
        subprocess.run([r'taskkill', r'/F', r'/T', r'/PID', str(process.pid)], capture_output=True)
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


class MultiVersionBuild:
    """
    Builds each version from a temporary git worktree. The checkout of the user does not change.
    """

    def __init__(self, args: argparse.Namespace, repo: Path, configs: typing.Sequence[Path]):
        """configs: the paths to try for the config of a version, relative to the root of the repository"""
        self.__args = args
        self.__repo = repo
        self.__configs = configs
        self.__output_dir = args.output_dir.resolve()
        # a short name: worktrees go in here, and windows has a path length limit
        self.__temp_dir = (paths.TEMP / 'tags' / sha1(str(self.__output_dir))[:8]).resolve()
        self.__git_lock = threading.Lock()  # git can fail if two processes change the worktrees
        self.__process_lock = threading.Lock()
        self.__processes: list[subprocess.Popen] = []
        self.__cancelled = False
        self.__previous_handlers = {}

    def __enter__(self):
        def on_signal(number, _):
            # a terminal that closes can send SIGHUP twice, and the second one must not stop the cleanup
            signal.signal(number, signal.SIG_IGN)
            raise SystemExit(128 + number)

        for name in (r'SIGTERM', r'SIGHUP'):
            number = getattr(signal, name, None)  # windows has no SIGHUP
            # nohup ignores SIGHUP
            if number is not None and signal.getsignal(number) != signal.SIG_IGN:
                self.__previous_handlers[number] = signal.signal(number, on_signal)
        # newer git cannot remove a worktree if a killed run left its path registered
        self.__remove_worktrees()
        delete_directory(self.__temp_dir)
        self.__temp_dir.mkdir(parents=True)
        return self

    def __exit__(self, type, value, traceback):
        self.__cancel()
        self.__remove_worktrees()
        if not self.__args.nocleanup:
            delete_directory(self.__temp_dir)
        for number, handler in self.__previous_handlers.items():
            signal.signal(number, handler)

    def __version_dir(self, version: Version, name: str) -> Path:
        return self.__temp_dir / (r'head' if version.is_head else version.name) / name

    def __remove_worktrees(self, parent: typing.Optional[Path] = None):
        parent = parent or self.__temp_dir
        with self.__git_lock:
            for line in git('worktree', 'list', '--porcelain', cwd=self.__repo).splitlines():
                key, _, value = line.partition(' ')
                if key == r'worktree' and parent in Path(value).parents:
                    run_git('worktree', 'remove', '--force', value, cwd=self.__repo)

    def __is_built_in_place(self, version: Version) -> bool:
        return version.is_head and version.commit == git('rev-parse', 'HEAD', cwd=self.__repo)

    def __source_dir(self, version: Version) -> Path:
        if self.__is_built_in_place(version):
            return self.__repo
        path = self.__version_dir(version, r'src')
        if path.exists():
            return path
        with self.__git_lock:
            git('worktree', 'add', '--detach', '--force', path, version.commit, cwd=self.__repo)
        has_submodules = re.search(r'^[ +]', run_git('submodule', 'status', cwd=self.__repo).stdout, flags=re.M)
        if has_submodules and (path / r'.gitmodules').is_file():
            # --init writes to the config, which all worktrees share with the checkout of the user
            active = run_git('config', '--get-all', 'submodule.active', cwd=self.__repo).stdout.splitlines()
            options = [o for pathspec in active or [r'.'] for o in (r'-c', rf'submodule.active={pathspec}')]
            git(*options, 'submodule', 'update', '--recursive', cwd=path)
        return path

    def __find_config(self, version: Version) -> typing.Optional[Path]:
        source_dir = self.__source_dir(version)
        return next((source_dir / c for c in self.__configs if (source_dir / c).is_file()), None)

    def __treats_warnings_as_errors(self, version: Version) -> bool:
        config = self.__find_config(version)
        if config is None:
            return False
        try:
            return bool(Warnings(toml.loads(read_all_text_from_file(config))).treat_as_errors)
        except (AttributeError, ValueError):
            return False  # the worker reports the errors in the config

    def __run_worker(self, version: Version, *worker_args, config: Path, threads: typing.Optional[int] = None):
        command = worker_command(
            self.__args,
            *worker_args,
            r'--temp-dir',
            str(self.__version_dir(version, r'temp')),
            config=config,
            threads=threads,
        )
        with self.__process_lock:
            if self.__cancelled:
                raise Error(r'cancelled')
            # a new session, so that the processes it starts can be killed with it
            process = start_worker(command, start_new_session=True)
            self.__processes.append(process)
        stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)

    def __print_output(self, result: subprocess.CompletedProcess, warnings: bool):
        everything = self.__args.verbose or result.returncode != 0
        if everything and result.stdout.strip():
            print(result.stdout.rstrip(), flush=True)
        if (everything or warnings) and result.stderr.strip():
            print(result.stderr.rstrip(), file=sys.stderr, flush=True)

    def __cancel(self):
        with self.__process_lock:
            self.__cancelled = True
            for process in self.__processes:
                kill_process_tree(process)

    def __build(self, version: Version, threads: int) -> typing.Optional[subprocess.CompletedProcess]:
        """Returns None if the version does not have a config."""
        config = self.__find_config(version)
        if config is None:
            return None
        output_dir = self.__output_dir if version.is_head else self.__version_dir(version, r'out')
        output_dir.mkdir(exist_ok=True, parents=True)
        result = self.__run_worker(
            version,
            r'--versions-in-navbar',
            r'--output-dir',
            str(output_dir),
            # feed.xml, sitemap.xml and 404.html belong at the root of the website
            *([] if version.is_head else [r'--no-site-artefacts']),
            config=config,
            threads=threads,
        )
        if not version.is_head:  # the post-build commands use the worktree of HEAD
            self.__remove_worktrees(self.__version_dir(version, r'src').parent)
        return result

    def __report(self, version: Version, future: futures.Future, progress: str) -> bool:
        """Prints the outcome of a build, and returns true if it was successful."""
        try:
            result = future.result()
            if result is None and not version.is_head:
                print(rf'{progress} {version.name} (skipped: it has no poxy.toml)', flush=True)
                return False
            print(rf'{progress} {version.name}', flush=True)
            if result is None:
                raise Error(r'it has no poxy.toml')
            self.__print_output(result, warnings=version.is_head)
            if result.returncode:
                raise Error(rf'poxy exited with code {result.returncode}')
            return True
        except Error as exc:
            message = rf'documentation generation failed for {Style.BRIGHT}{version.name}{Style.RESET_ALL}: {exc}'
            if version.is_head:
                raise Error(message) from exc
            if self.__args.werror:
                raise WarningTreatedAsError(message) from exc
            warn(message)
            return False

    def build(self, versions: typing.Sequence[Version]) -> list[Version]:
        """Builds the versions, and returns the ones that were successful. The first one is the default branch."""
        if self.__args.werror is None:
            # old configs cannot be changed, so they must not decide if the run fails
            werror = self.__treats_warnings_as_errors(versions[0])
            self.__args = argparse.Namespace(**{**vars(self.__args), r'werror': werror})
        threads = thread_count(self.__args.threads)
        jobs = min(len(versions), threads)
        print(rf'Generating documentation ({jobs} at a time)', flush=True)
        successful = set()
        with futures.ThreadPoolExecutor(jobs) as pool:
            try:
                pending = {pool.submit(self.__build, v, max(threads // jobs, 1)): v for v in versions}
                for i, future in enumerate(futures.as_completed(pending)):
                    if self.__report(pending[future], future, rf'    [{i + 1}/{len(versions)}]'):
                        successful.add(pending[future])
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                self.__cancel()
                raise

        versions = [v for v in versions if v in successful]
        for version in versions:
            for kind in (r'html', r'xml'):
                source = self.__version_dir(version, r'out') / kind
                if source.is_dir():
                    dest = self.__output_dir / kind / version.name
                    shutil.copytree(source, dest, copy_function=shutil.move, dirs_exist_ok=True)
        return versions

    def run_post_build_commands(self, head: Version):
        """Runs the commands once, over the output of all the versions."""
        config = self.__find_config(head)
        assert config is not None
        result = self.__run_worker(head, r'--post-build-only', r'--output-dir', str(self.__output_dir), config=config)
        self.__print_output(result, warnings=True)
        if result.returncode:
            raise Error(r'post-build commands failed')


# =======================================================================================================================
# linking
# =======================================================================================================================

RX_SELECTOR_PLACEHOLDER = re.compile(
    rb'<li>\s*<span\s+class="poxy-navbar-version-selector"\s*>\s*FIXME\s*</span>\s*</li>', flags=re.I
)


def link_versions(html_dir: Path, versions: typing.Sequence[Version]):
    """Replaces the placeholder in the navbar of each page with links to the same page in the other versions."""
    dirs = {v: html_dir if v.is_head else html_dir / v.name for v in versions}
    pages = {v: {f.name for f in get_all_files(dirs[v], any=r'*.html')} for v in versions}

    def make_selector(version: Version, page: str) -> bytes:
        links = []
        for other in versions:
            href = page if page in pages[other] else r'index.html'
            if other is not version:
                href = (r'' if version.is_head else r'../') + (r'' if other.is_head else rf'{other.name}/') + href
            links.append(rf'<li><a href="{html.escape(href)}">{other.label}</a></li>')
        return (
            r'<li class="poxy-navbar-version-selector">'
            rf'<a href="{html.escape(page)}">Version: {version.label}</a><ol>{"".join(links)}</ol></li>'
        ).encode()

    for version in versions:
        for page in pages[version]:
            path = dirs[version] / page
            text = path.read_bytes()
            if RX_SELECTOR_PLACEHOLDER.search(text):
                selector = make_selector(version, page)
                path.write_bytes(RX_SELECTOR_PLACEHOLDER.sub(lambda m: selector, text))


# =======================================================================================================================
# entry point
# =======================================================================================================================


def build_all_versions(args: argparse.Namespace):
    print(r'Running in git-tags mode', flush=True)

    config = args.config.resolve()
    if not config.exists():
        raise Error(rf"Config '{config}' did not exist")
    repo = Path(git('rev-parse', '--show-toplevel', cwd=config if config.is_dir() else config.parent)).resolve()

    if has_origin(repo):
        print(r'Fetching...', flush=True)
        fetch = run_git('fetch', '--tags', 'origin', cwd=repo)
        if fetch.returncode:
            warn(rf'could not fetch, so the versions may be out of date: {fetch.stderr.strip()}')

    versions = find_versions(repo, args.squash_patches, args.min_version)
    print('\n'.join([r'Versions:', *[rf'    {v.name}' for v in versions]]), flush=True)

    with MultiVersionBuild(args, repo, config_candidates(config, repo)) as build:
        built = build.build(versions)
        if args.html:
            print(r'Linking versions in HTML output', flush=True)
            link_versions(args.output_dir.resolve() / r'html', built)
        if args.html or args.xml:
            build.run_post_build_commands(versions[0])


__all__ = ['build_all_versions']
