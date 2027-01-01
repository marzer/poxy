#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Tests for --git-tags. Most of them replace the workers with a script that does not need doxygen.
"""

import importlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from utils import POXY_MAIN, doxygen_available

from poxy import git_tags, paths
from poxy.utils import Error, WarningTreatedAsError

# 'from poxy import main' gives the function of the same name
poxy_main = importlib.import_module('poxy.main')

CONFIG = "name = 'x'\n[sources]\npaths = ['src']\n"
WERROR = '[warnings]\ntreat_as_errors = true\n'
HEADER = '#pragma once\n\n/// @brief A widget.\nstruct widget { int v; };\n'

# writes a page that lists the files next to the config, and a page for each .h file
FAKE_WORKER = r'''
import argparse, pathlib, subprocess, sys, time
args = argparse.ArgumentParser(allow_abbrev=False)
args.add_argument('config', type=pathlib.Path)
args.add_argument('--output-dir', type=pathlib.Path)
args.add_argument('--temp-dir')
args.add_argument('--threads')
args.add_argument('--post-build-only', action='store_true')
args, options = args.parse_known_args()
config = args.config.read_text()
if args.post_build_only:
    (args.output_dir / 'post.txt').write_text(config)
    sys.exit()
print('worker stdout')
print('worker stderr', file=sys.stderr)
if 'fail' in config:
    sys.exit(3)
if 'hang' in config:
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    (args.output_dir / 'child.pid').write_text(str(child.pid))
    time.sleep(60)
root = args.config.parent
files = sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and '.git' not in p.parts)
for kind in ('html', 'xml'):
    if ('--no-' + kind) not in options and (kind == 'html' or '--xml' in options):
        out = args.output_dir / kind
        out.mkdir(exist_ok=True, parents=True)
        nav = '<li><span class="poxy-navbar-version-selector">FIXME</span></li>'
        (out / 'index.html').write_text('\n'.join([nav, config, 'threads ' + args.threads, *options, *files]))
        for file in root.rglob('*.h'):
            (out / (file.stem + '.html')).write_text(nav + file.read_text())
'''


@pytest.fixture(autouse=True)
def _no_user_git_config(monkeypatch):
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)


def git(cwd, *args) -> str:
    command = ['git', '-c', 'user.name=x', '-c', 'user.email=x@example.com', '-c', 'init.defaultBranch=main', *args]
    return subprocess.run(command, cwd=cwd, check=True, capture_output=True, encoding='utf-8').stdout.strip()


def commit(repo, files, tag=None, remove=()):
    for name in remove:
        git(repo, 'rm', '-rq', name)
    for name, text in files.items():
        path = Path(repo, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(repo, 'add', '-A', '-f')
    git(repo, 'commit', '--allow-empty', '-qm', 'x')
    if tag:
        git(repo, 'tag', tag)


class Project:
    """a repository, a clone of it, and an output directory"""

    def __init__(self, root: Path, monkeypatch):
        self.root = root
        self.monkeypatch = monkeypatch
        self.origin = root / 'origin'
        self.clone = root / 'clone'
        self.output_dir = root / 'out'
        for path in (self.origin, self.output_dir):
            path.mkdir()
        git(self.origin, 'init', '-q')

    def make_clone(self):
        git(self.root, 'clone', '-q', self.origin, self.clone)

    def run(self, *args, config=None):
        config = str(config or self.clone)
        argv = ['poxy', '--git-tags', f'--output-dir={self.output_dir}', *args, config]
        self.monkeypatch.setattr(sys, 'argv', argv)
        poxy_main.main(invoker=False)

    def page(self, name='index.html', version='') -> str:
        return Path(self.output_dir, 'html', version, name).read_text()

    def built(self) -> list:
        """the versions in the output. HEAD is '.'"""
        html_dir = self.output_dir / 'html'
        return sorted(p.parent.relative_to(html_dir).as_posix() for p in html_dir.rglob('index.html'))


@pytest.fixture
def project(tmp_path, monkeypatch):
    worker = tmp_path / 'worker.py'
    worker.write_text(FAKE_WORKER)
    real_worker_command = git_tags.worker_command
    monkeypatch.setattr(
        git_tags,
        'worker_command',
        lambda *args, **kwargs: [sys.executable, str(worker), *real_worker_command(*args, **kwargs)[2:]],
    )
    monkeypatch.setattr(paths, 'TEMP', tmp_path / 'temp')
    project = Project(tmp_path, monkeypatch)
    commit(project.origin, {'poxy.toml': CONFIG, 'src/w.h': HEADER}, 'v1.0.0')
    yield project

    if project.clone.is_dir():
        assert len(git(project.clone, 'worktree', 'list').splitlines()) == 1
        assert not list((tmp_path / 'temp').rglob('src'))


# =======================================================================================================================
# version selection
# =======================================================================================================================


@pytest.mark.parametrize(
    'text, expected',
    [
        ('v1.2.3', (1, 2, 3, 0)),
        ('V2', (2, 0, 0, 0)),
        ('1.2.3.4', (1, 2, 3, 4)),
        ('v1.2.3-rc1', None),
        ('v.1.3.2', None),
        ('lib-1.0.0', None),
        ('v1.2.', None),
    ],
)
def test_parse_version(text, expected):
    assert git_tags.parse_version(text) == expected


@pytest.mark.parametrize(
    'squash, min_version, expected',
    [
        (True, None, 'main v3.0.1 v2.1.1 v2.0.0'),
        (False, None, 'main v3.0.1 v3.0.0 v2.1.1 v2.1.0 v2.0.0'),
        (True, 'v2.1', 'main v3.0.1 v2.1.1'),
        (True, '9.0', 'main'),
        (True, '-3', 'main v3.0.1 v2.1.1'),
        (True, '-1', 'main'),
        (True, '-99', 'main v3.0.1 v2.1.1 v2.0.0'),
    ],
)
def test_filter_versions(squash, min_version, expected):
    tags = ('v3.0.1', 'v3.0.0', 'v2.1.1', 'v2.1.0', 'v2.0.0')
    versions = [git_tags.Version('main'), *[git_tags.Version(t, git_tags.parse_version(t)) for t in tags]]
    assert ' '.join([v.name for v in git_tags.filter_versions(versions, squash, min_version)]) == expected


@pytest.mark.parametrize('min_version, expected', [('20240101', 'main 20240116.2'), ('20250101', 'main')])
def test_min_version_never_removes_the_default_branch(min_version, expected):
    versions = [git_tags.Version('main'), git_tags.Version('20240116.2', (20240116, 2, 0, 0))]
    assert ' '.join([v.name for v in git_tags.filter_versions(versions, True, min_version)]) == expected


def test_a_floating_tag_does_not_replace_a_release(project):
    for tag in ('v1.1.0', 'v1'):
        git(project.origin, 'tag', tag)
    assert [v.name for v in git_tags.find_versions(project.origin, True, None)] == ['main', 'v1.1.0', 'v1.0.0']


@pytest.mark.parametrize('min_version', ['x', '-0', '-1.0', ''])
def test_filter_versions_rejects_a_bad_min_version(min_version):
    with pytest.raises(Error, match='min-version'):
        git_tags.filter_versions([git_tags.Version('main')], True, min_version)


def test_config_candidates(tmp_path):
    (tmp_path / 'docs').mkdir()
    (tmp_path / 'libs/a/docs').mkdir(parents=True)

    def candidates(path):
        return [p.as_posix() for p in git_tags.config_candidates(tmp_path / path, tmp_path)]

    assert candidates('docs/poxy.toml')[:2] == ['docs/poxy.toml', 'poxy.toml']
    assert candidates('docs')[0] == 'docs/poxy.toml'
    assert 'doc/poxy.toml' in candidates('docs')
    assert candidates('') == candidates('')[:4] * 2
    # the poxy.toml at the root belongs to a different project
    assert candidates('libs/a/docs/poxy.toml') == ['libs/a/docs/poxy.toml']
    assert 'poxy.toml' not in candidates('libs/a')


def test_default_branch_without_origin_head(project):
    project.make_clone()
    git(project.clone, 'checkout', '-qb', 'feature')
    git(project.clone, 'remote', 'set-head', 'origin', '--delete')
    assert git_tags.find_default_branch(project.clone) == 'main'


def test_default_branch_without_origin(project):
    git(project.origin, 'checkout', '-qb', 'feature')
    assert git_tags.find_default_branch(project.origin) == 'feature'


@pytest.mark.parametrize(
    'local_changes, remote_changes, expected', [(1, 0, 'main'), (0, 1, 'origin/main'), (1, 1, 'origin/main')]
)
def test_head_commit(project, capfd, local_changes, remote_changes, expected):
    project.make_clone()
    for repo, changes in ((project.clone, local_changes), (project.origin, remote_changes)):
        for i in range(changes):
            commit(repo, {'x.txt': f'{repo} {i}'})
    git(project.clone, 'fetch', '-q')
    assert git_tags.find_head_commit(project.clone, 'main') == git(project.clone, 'rev-parse', expected)
    assert ('diverged' in capfd.readouterr().err) == (local_changes == remote_changes)


# =======================================================================================================================
# building
# =======================================================================================================================


def test_head_is_built_in_place_and_tags_are_not(project):
    project.make_clone()
    (project.clone / 'src/untracked.h').write_text('')
    (project.clone / 'src/w.h').write_text('uncommitted')
    project.run()
    assert project.built() == ['.', 'v1.0.0']
    assert 'src/untracked.h' in project.page()
    assert 'src/untracked.h' not in project.page(version='v1.0.0')
    assert 'uncommitted' in project.page('w.html')
    assert 'uncommitted' not in project.page('w.html', version='v1.0.0')
    assert git(project.clone, 'status', '--short').split() == ['M', 'src/w.h', '??', 'src/untracked.h']


def test_launch_opens_the_root_of_the_site_once(project, monkeypatch):
    opened = []
    monkeypatch.setattr(poxy_main, 'open_in_browser', opened.append)
    project.make_clone()
    project.run('--launch')
    assert opened == [project.output_dir / 'html' / 'index.html']
    assert project.built() == ['.', 'v1.0.0']
    for version in project.built():
        assert '--launch' not in project.page(version=version)


def test_head_is_the_default_branch_when_another_is_checked_out(project):
    project.make_clone()
    commit(project.origin, {'poxy.toml': CONFIG + '# new main', 'src/new.h': ''})
    git(project.clone, 'checkout', '-qb', 'feature')
    commit(project.clone, {'poxy.toml': CONFIG + '# feature'})
    local_main = git(project.clone, 'rev-parse', 'main')
    project.run()
    assert 'src/new.h' in project.page()
    assert '# new main' in (project.output_dir / 'post.txt').read_text()
    assert git(project.clone, 'rev-parse', 'main') == local_main
    assert git(project.clone, 'rev-parse', '--abbrev-ref', 'HEAD') == 'feature'


def test_a_clone_like_the_one_from_actions_checkout(project):
    commit(project.origin, {'src/new.h': ''})
    project.clone.mkdir()
    git(project.clone, 'init', '-q')
    git(project.clone, 'remote', 'add', 'origin', project.origin)
    git(project.clone, 'config', 'remote.origin.followRemoteHEAD', 'never')
    git(project.clone, 'fetch', '-q', 'origin', '+refs/heads/*:refs/remotes/origin/*', '+refs/tags/*:refs/tags/*')
    git(project.clone, 'checkout', '-q', 'refs/tags/v1.0.0')
    project.run()
    assert 'src/new.h' in project.page()
    assert 'src/new.h' not in project.page(version='v1.0.0')


def test_a_failed_fetch_is_a_warning(project, capfd):
    project.make_clone()
    project.origin.rename(project.root / 'moved')
    project.run()
    assert project.built() == ['.', 'v1.0.0']
    assert 'could not fetch' in capfd.readouterr().err


def test_a_branch_with_the_name_of_a_tag(project):
    commit(project.origin, {'src/new.h': ''})
    project.make_clone()
    git(project.clone, 'branch', 'v1.0.0', 'main')
    project.run()
    assert 'src/new.h' not in project.page(version='v1.0.0')


def test_a_tag_that_contains_generated_html(project):
    commit(project.origin, {'html/index.html': 'old'}, 'v1.1.0')
    commit(project.origin, {}, remove=['html'])
    project.make_clone()
    project.output_dir = project.clone
    project.run()
    assert project.built() == ['.', 'v1.0.0', 'v1.1.0']


def test_the_config_can_move_between_versions(project):
    commit(project.origin, {'docs/poxy.toml': CONFIG}, remove=['poxy.toml'])
    project.make_clone()
    project.run(config=project.clone / 'docs')
    assert project.built() == ['.', 'v1.0.0']


def test_a_version_without_a_config_is_skipped(project, capfd):
    commit(project.origin, {}, 'v1.1.0', remove=['poxy.toml'])
    commit(project.origin, {'poxy.toml': CONFIG})
    project.make_clone()
    project.run('--werror')
    assert project.built() == ['.', 'v1.0.0']
    assert 'v1.1.0 (skipped' in capfd.readouterr().out


def test_a_failure_of_head_is_an_error(project, capfd):
    commit(project.origin, {'poxy.toml': CONFIG + '# fail'})
    project.make_clone()
    with pytest.raises(Error, match='main.*code 3'):
        project.run()
    captured = capfd.readouterr()
    assert 'worker stdout' in captured.out
    assert 'worker stderr' in captured.err


def test_a_failure_of_a_tag_is_a_warning(project, capfd):
    commit(project.origin, {'poxy.toml': CONFIG + '# fail'}, 'v1.1.0')
    commit(project.origin, {'poxy.toml': CONFIG})
    project.make_clone()
    project.run()
    assert project.built() == ['.', 'v1.0.0']
    assert 'v1.1.0' not in project.page()
    captured = capfd.readouterr()
    assert captured.out.count('worker stdout') == 1  # that of v1.1.0
    assert captured.err.count('worker stderr') == 2  # and that of HEAD
    assert re.search('failed for.*v1.1.0', captured.err)

    with pytest.raises(WarningTreatedAsError, match='v1.1.0'):
        project.run('--werror')

    commit(project.origin, {'poxy.toml': CONFIG + WERROR})
    with pytest.raises(WarningTreatedAsError, match='v1.1.0'):
        project.run()


@pytest.mark.parametrize(
    'head, tag, args, expected',
    [
        ('', WERROR, [], '--no-werror'),
        (WERROR.replace('true', 'false'), WERROR, [], '--no-werror'),
        (WERROR, '', [], '--werror'),
        (WERROR, WERROR, ['--no-werror'], '--no-werror'),
        ('', '', ['--werror'], '--werror'),
    ],
)
def test_the_config_of_head_decides_if_warnings_are_errors(project, head, tag, args, expected):
    commit(project.origin, {'poxy.toml': CONFIG + tag}, 'v1.1.0')
    commit(project.origin, {'poxy.toml': CONFIG + head})
    project.make_clone()
    project.run(*args)
    for version in ('', 'v1.1.0', 'v1.0.0'):
        assert expected in project.page(version=version).splitlines()


@pytest.mark.parametrize('config', ['name = ', 'warnings = 1', '[warnings]\ntreat_as_errors = []'])
def test_the_worker_reports_an_invalid_config(project, config):
    commit(project.origin, {'poxy.toml': config + '\n# fail'})
    project.make_clone()
    with pytest.raises(Error, match='main.*code 3'):
        project.run()


def test_the_other_options_come_from_the_config_of_each_version(project):
    options = 'theme = "dark"\n[blog]\ndrafts = true\n'
    commit(project.origin, {'poxy.toml': options}, 'v1.1.0')
    commit(project.origin, {'poxy.toml': CONFIG})
    project.make_clone()
    project.run()
    for version in ('', 'v1.1.0'):
        assert not re.search('--(no-)?drafts|--theme', project.page(version=version))


@pytest.mark.parametrize('threads, expected', [(0, 4), (2, 1), (1, 1)])
def test_threads_are_divided_between_the_versions(project, monkeypatch, threads, expected):
    monkeypatch.setattr(os, 'cpu_count', lambda: 8)
    project.make_clone()
    project.run(f'--threads={threads}')
    assert f'threads {expected}\n' in project.page()
    assert f'threads {expected}\n' in project.page(version='v1.0.0')


def test_site_artefacts_are_only_built_for_head(project):
    project.make_clone()
    project.run()
    assert '--no-site-artefacts' not in project.page()
    assert '--no-site-artefacts' in project.page(version='v1.0.0')


def test_xml_only(project):
    project.make_clone()
    project.run('--xml', '--no-html')
    assert (project.output_dir / 'xml/v1.0.0/index.html').is_file()
    assert (project.output_dir / 'post.txt').is_file()
    assert not (project.output_dir / 'html').exists()


def test_no_output(project):
    project.make_clone()
    project.run('--no-html')
    assert not list(project.output_dir.iterdir())


@pytest.fixture
def allow_local_submodules(monkeypatch):
    # git does not clone a submodule from a local path unless this is set
    monkeypatch.setenv('GIT_CONFIG_COUNT', '1')
    monkeypatch.setenv('GIT_CONFIG_KEY_0', 'protocol.file.allow')
    monkeypatch.setenv('GIT_CONFIG_VALUE_0', 'always')


@pytest.mark.usefixtures('allow_local_submodules')
@pytest.mark.parametrize('clone_all', [True, False])
def test_submodules_that_only_old_versions_have(project, clone_all):
    for name in ('nested', 'lib', 'old'):
        repo = project.root / name
        repo.mkdir()
        git(repo, 'init', '-q')
        commit(repo, {f'{name}.h': ''})
    git(project.root / 'lib', 'submodule', 'add', '-q', project.root / 'nested', 'nested')
    commit(project.root / 'lib', {})
    git(project.origin, 'submodule', 'add', '-q', project.root / 'lib', 'lib')
    git(project.origin, 'submodule', 'add', '-q', '../old', 'old')
    for minor in range(1, 7):
        commit(project.origin, {}, f'v1.{minor}.0')
    commit(project.origin, {}, remove=['old'])
    if clone_all:
        git(project.root, 'clone', '-q', '--recurse-submodules', project.origin, project.clone)
    else:
        project.make_clone()
        git(project.clone, 'submodule', 'update', '-q', '--init')
    config = (project.clone / '.git/config').read_bytes()

    project.run()
    assert project.built() == ['.', *[f'v1.{minor}.0' for minor in range(7)]]
    for minor in range(1, 7):
        page = project.page(version=f'v1.{minor}.0')
        assert 'old/old.h' in page and 'lib/lib.h' in page and 'lib/nested/nested.h' in page
    assert (project.clone / '.git/config').read_bytes() == config


@pytest.mark.usefixtures('allow_local_submodules')
def test_submodules_are_at_the_commit_of_the_version(project):
    lib = project.root / 'lib'
    lib.mkdir()
    git(lib, 'init', '-q')
    commit(lib, {'old.h': ''})
    git(project.origin, 'submodule', 'add', '-q', lib, 'lib')
    commit(project.origin, {}, 'v1.1.0')
    commit(lib, {'new.h': ''}, remove=['old.h'])
    git(project.origin / 'lib', 'pull', '-q')
    commit(project.origin, {})
    git(project.root, 'clone', '-q', '--recurse-submodules', project.origin, project.clone)
    project.run()
    assert 'lib/new.h' in project.page()
    assert 'lib/old.h' in project.page(version='v1.1.0')
    assert 'lib/new.h' not in project.page(version='v1.1.0')


def test_worktrees_left_by_a_killed_run_are_removed(project):
    project.make_clone()
    project.run('--nocleanup')
    (temp_dir,) = (project.root / 'temp/tags').iterdir()
    user_worktree = project.root / 'worktree'
    for path in (temp_dir / 'v1.0.0/src', temp_dir / 'v9.0.0/src', user_worktree):
        git(project.clone, 'worktree', 'add', '--detach', path, 'v1.0.0')
    user_worktree.rename(project.root / 'moved')  # like one on a drive that is not mounted

    project.run()
    assert project.built() == ['.', 'v1.0.0']
    worktrees = git(project.clone, 'worktree', 'list', '--porcelain')
    assert temp_dir.as_posix() not in worktrees
    assert user_worktree.as_posix() in worktrees
    git(project.clone, 'worktree', 'prune')


@pytest.mark.skipif(sys.platform == 'win32', reason='needs posix signals')
@pytest.mark.parametrize('name', ['SIGTERM', 'SIGHUP'])
def test_a_signal_stops_the_workers(project, name):
    number = getattr(signal, name)
    previous = signal.getsignal(number)
    if previous == signal.SIG_IGN:
        pytest.skip('the parent of the tests ignores this signal')

    commit(project.origin, {'poxy.toml': CONFIG + '# hang'})
    project.make_clone()
    pid_file = project.output_dir / 'child.pid'
    pids = []
    kill_times = []

    def kill_self():
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not (pid_file.is_file() and pid_file.read_text()):
            time.sleep(0.02)
        pids.append(int(pid_file.read_text()))
        kill_times.append(time.monotonic())
        os.kill(os.getpid(), number)

    threading.Thread(target=kill_self, daemon=True).start()
    with pytest.raises(SystemExit) as excinfo:
        project.run()
    assert excinfo.value.code == 128 + number
    assert time.monotonic() - kill_times[0] < 20  # the child of the worker sleeps for 60 seconds
    assert signal.getsignal(number) == previous

    def is_running(pid) -> bool:
        state = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, encoding='utf-8').stdout
        return bool(state.strip()) and not state.startswith('Z')

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and is_running(pids[0]):
        time.sleep(0.02)
    assert not is_running(pids[0])


# =======================================================================================================================
# linking
# =======================================================================================================================


def test_link_versions(tmp_path):
    placeholder = '<li>\n<span class="poxy-navbar-version-selector">FIXME</span>\n</li>'
    for name in ('index.html', 'a.html', 'v1.0/index.html', 'v1.0/b.html'):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(f'<ul>{placeholder}</ul>')
    not_utf8 = b'\xff\r\n'
    (tmp_path / 'user.html').write_bytes(not_utf8)
    git_tags.link_versions(tmp_path, [git_tags.Version('main'), git_tags.Version('v1.0', (1, 0, 0, 0))])

    def links(name):
        return re.findall(r'<a href="(.+?)">(.+?)</a>', (tmp_path / name).read_text())

    assert links('a.html') == [('a.html', 'Version: HEAD'), ('a.html', 'HEAD'), ('v1.0/index.html', 'v1.0')]
    assert links('v1.0/index.html') == [
        ('index.html', 'Version: v1.0'),
        ('../index.html', 'HEAD'),
        ('index.html', 'v1.0'),
    ]
    assert links('v1.0/b.html')[1:] == [('../index.html', 'HEAD'), ('b.html', 'v1.0')]
    assert (tmp_path / 'user.html').read_bytes() == not_utf8


# =======================================================================================================================
# with doxygen
# =======================================================================================================================


@pytest.mark.skipif(sys.platform == 'win32', reason='needs a shell script on the PATH')
@pytest.mark.skipif(not doxygen_available(), reason='doxygen not found on PATH')
def test_with_real_workers(tmp_path):
    origin = tmp_path / 'origin'
    origin.mkdir()
    git(origin, 'init')
    # the old version has assets and a changelog that HEAD does not have
    old_config = 'jquery = true\nchangelog = true\n' + CONFIG
    commit(origin, {'poxy.toml': old_config, 'src/w.h': HEADER, 'CHANGELOG.md': '# Changelog\n\n## v1\n\n- x\n'}, 'v1')
    commit(origin, {'poxy.toml': CONFIG})

    clone = tmp_path / 'clone'
    git(tmp_path, 'clone', origin, clone)
    git(clone, 'checkout', '--detach')
    original = git(clone, 'rev-parse', 'HEAD')

    # another poxy and python3 on the PATH must not be used
    stub_dir = tmp_path / 'bin'
    stub_dir.mkdir()
    for name in ('poxy', 'python3'):
        stub = stub_dir / name
        stub.write_text(f'#!/bin/sh\necho {name} >> "{tmp_path}/stubs.log"\nexit 1\n')
        stub.chmod(0o755)

    out = tmp_path / 'out'
    out.mkdir()
    result = subprocess.run(
        [sys.executable, str(POXY_MAIN), str(clone), '--git-tag', f'--output-dir={out}'],
        cwd=clone,
        env={**os.environ, 'PATH': f'{stub_dir}{os.pathsep}{os.environ["PATH"]}'},
        capture_output=True,
        encoding='utf-8',
    )
    assert not (tmp_path / 'stubs.log').exists()
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'failed' not in result.stderr
    assert git(clone, 'rev-parse', 'HEAD') == original
    assert git(clone, 'rev-parse', '--abbrev-ref', 'HEAD') == 'HEAD'

    for page in ('structwidget.html', 'v1/structwidget.html'):
        path = out / 'html' / page
        hrefs = re.findall(r'(?:href|src)="([^"#?:]+)["#?]', path.read_text(encoding='utf-8'))
        assert len(hrefs) > 10
        assert [h for h in hrefs if not (path.parent / h).exists()] == []
    assert 'jquery' in (out / 'html/v1/structwidget.html').read_text(encoding='utf-8')
