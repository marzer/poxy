#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
The various entry-point methods used when poxy is invoked from the command line.
"""

import argparse
import datetime
import itertools
import subprocess
import sys
import webbrowser
import zipfile
from pathlib import Path

import colorama
from colorama import Fore, Style

from . import config, css, doxygen, emoji, git_tags, mcss, paths
from .mdfilter import slugify
from .run import run
from .schemas import SchemaError
from .utils import *
from .version import *
from .workers import start_worker, worker_command


def _invoker(func, **kwargs):
    colorama.init()
    try:
        func(**kwargs)
    except KeyboardInterrupt:
        sys.exit(130)
    except WarningTreatedAsError as err:
        print(rf'{Style.BRIGHT}{Fore.RED}error:{Style.RESET_ALL} {err} (warning treated as error)', file=sys.stderr)
        sys.exit(1)
    except SchemaError as err:
        print(err, file=sys.stderr)
        sys.exit(1)
    except Error as err:
        print(rf'{Style.BRIGHT}{Fore.RED}error:{Style.RESET_ALL} {err}', file=sys.stderr)
        sys.exit(1)
    except Exception as err:
        print(f'\n{Fore.RED}*************{Style.RESET_ALL}\n', file=sys.stderr)
        print_exception(err, include_type=True, include_traceback=True, skip_frames=1)
        print(
            f'{Fore.RED}*************\n'
            '\nYou appear to have triggered an internal bug!'
            '\nPlease re-run poxy with --bug-report and file an issue at github.com/marzer/poxy/issues'
            '\nMany thanks!'
            f'\n\n*************{Style.RESET_ALL}',
            file=sys.stderr,
        )
        sys.exit(1)
    sys.exit(0)


def make_boolean_optional_arg(args: argparse.ArgumentParser, name: str, default, help='', **kwargs):
    name = name.strip().lstrip('-')
    action = args.add_argument(rf'--{name}', default=default, action=argparse.BooleanOptionalAction, **kwargs)
    action.help = help


def bug_report(args: argparse.Namespace):
    if args.git_tags:
        raise Error(r'--git-tags is currently incompatible with --bug-report. This will be fixed in a later version!')

    bug_report_zip = (Path.cwd() / r'poxy_bug_report.zip').resolve()

    print(r'Preparing output paths')
    delete_directory(paths.BUG_REPORT_DIR)
    delete_file(bug_report_zip)
    paths.BUG_REPORT_DIR.mkdir(exist_ok=True, parents=True)

    print(r'Invoking poxy')
    process = start_worker(
        worker_command(
            args,
            r'--verbose',
            r'--nocleanup',
            r'--keep-original-xml',
            r'--output-dir',
            str(paths.BUG_REPORT_DIR),
            r'--temp-dir',
            str(paths.BUG_REPORT_DIR / r'temp'),
            r'--copy-config-to',
            str(paths.BUG_REPORT_DIR),
        )
    )
    stdout, stderr = process.communicate()

    if stdout:
        print(r'Writing stdout')
        write_text(paths.BUG_REPORT_DIR / r'stdout.txt', stdout)

    if stderr:
        print(r'Writing stderr')
        write_text(paths.BUG_REPORT_DIR / r'stderr.txt', stderr)

    print(r'Writing metadata')
    try:
        doxygen_version = doxygen.raw_version_string()
    except Exception:
        doxygen_version = r'--version failed'
    metadata = {
        r'version': VERSION_STRING,
        r'args': sys.argv[1:],
        r'returncode': process.returncode,
        r'doxygen': doxygen_version,
    }
    write_text(paths.BUG_REPORT_DIR / r'metadata.txt', ''.join(f'{k}: {v}\n' for k, v in metadata.items()))

    # zip file
    print(r'Zipping files')
    with zipfile.ZipFile(str(bug_report_zip), 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zip:
        file_prefix_len = len(str(paths.BUG_REPORT_DIR))
        for file in get_all_files(paths.BUG_REPORT_DIR, recursive=True):
            if file.suffix is not None and file.suffix.lower() in (r'.pyc',):
                continue
            relative_file = str(file)[file_prefix_len:].replace('\\', '/').strip('/')
            zip.write(file, arcname=rf'poxy_bug_report/{relative_file}')

    print(r'Cleaning up')
    delete_directory(paths.BUG_REPORT_DIR)

    print(
        f'Zip generated: {Style.BRIGHT}{bug_report_zip}{Style.RESET_ALL}\n'
        rf'{Fore.CYAN}{Style.BRIGHT}Please attach this file when you make a report at https://github.com/marzer/poxy/issues, thanks!{Style.RESET_ALL}'
    )


def open_in_browser(page: Path):
    try:
        webbrowser.get()  # raises an error if there is no browser
        # webbrowser.open() can wait for the browser to exit, and lets it print to the terminal
        subprocess.Popen(
            [sys.executable, r'-I', r'-m', r'webbrowser', page.as_uri()],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (webbrowser.Error, OSError) as exc:
        raise Error(rf'could not open {page} in a browser: {exc}') from exc


def main(invoker=True):
    """
    The entry point when the library is invoked as `poxy`.
    """
    if invoker:
        _invoker(main, invoker=False)
        return

    # yapf: disable
    args = argparse.ArgumentParser(
        description=
        rf'{Fore.CYAN}{Style.BRIGHT}'
        r'''  _ __   _____  ___   _ ''' '\n'
        r''' | '_ \ / _ \ \/ / | | |''' '\n'
        r''' | |_) | (_) >  <| |_| |''' '\n'
        r''' | .__/ \___/_/\_\\__, |''' '\n'
        r''' | |               __/ |''' '\n'
        r''' |_|              |___/ ''' rf'{Style.RESET_ALL} v{VERSION_STRING} - github.com/marzer/poxy'
        '\n\n'
        r'Generate fancy C++ documentation.',
        formatter_class=argparse.RawTextHelpFormatter
    )
    # yapf: enable

    # --------------------------------------------------------------
    # public user-facing arguments
    # --------------------------------------------------------------

    args.add_argument(
        r'config',
        type=Path,
        nargs='?',
        default=Path.cwd(),
        help=r'path to poxy.toml or a directory containing it (default: .)',
    )
    args.add_argument(r'-v', r'--verbose', action=r'store_true', help=r"enable very noisy diagnostic output")  #
    make_boolean_optional_arg(args, r'html', default=True, help=r'specify whether HTML output is required')  #
    args.add_argument(
        r'--ppinclude',  #
        type=str,
        default=None,
        metavar=r'<regex>',
        help=r"pattern matching HTML file names to post-process (default: all)",
    )
    args.add_argument(
        r'--ppexclude',  #
        type=str,
        default=None,
        metavar=r'<regex>',
        help=r"pattern matching HTML file names to exclude from post-processing (default: %(default)s)",
    )
    args.add_argument(
        r'--theme',  #
        choices=[r'auto', r'light', r'dark', r'custom'],
        default=None,
        help=r'sets the default visual theme (default: read from config)',
    )
    args.add_argument(
        r'--threads',
        type=int,
        default=0,
        metavar=r'N',
        help=r"set the number of threads to use (default: automatic)",  #
    )
    args.add_argument(r'--version', action=r'store_true', help=r"print the version and exit", dest=r'print_version')  #
    make_boolean_optional_arg(args, r'xml', default=False, help=r'specify whether XML output is required')  #
    make_boolean_optional_arg(
        args, r'werror', default=None, help=r'treat warnings as errors (default: read from config)'
    )  #
    make_boolean_optional_arg(
        args, r'drafts', default=None, help=r'include blog posts marked as drafts (default: read from config)'
    )  #
    args.add_argument(
        r'--launch',
        action=r'store_true',
        help=r"open index.html in the default browser when finished",  #
    )
    args.add_argument(
        r'--bug-report',
        action=r'store_true',
        help=r"captures all output in a zip file for easier bug reporting.",  #
    )
    args.add_argument(
        r'--git-tags',
        action=r'store_true',
        help=r"add git-tag-based semver version switcher to the generated HTML",  #
    )
    make_boolean_optional_arg(
        args,
        r'squash-patches',
        default=True,
        help='when using --git-tags and two version tags differ by a patch number,\ngenerate docs for the highest one only (default: %(default)s)',
    )
    args.add_argument(
        r'--min-version',
        type=str,
        default=None,
        metavar='<version>',
        help='sets the minimum version number to emit when using --git-tags,\nor a negative integer to mean "the last N versions". (default: %(default)s)',
    )

    # --------------------------------------------------------------
    # hidden/developer-only/deprecated/diagnostic arguments
    # --------------------------------------------------------------

    args.add_argument(r'--where', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--nocleanup', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--noassets', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--update-styles', action=r'store_true', help=argparse.SUPPRESS)  #
    make_boolean_optional_arg(args, r'update-fonts', default=None, help=argparse.SUPPRESS)
    args.add_argument(r'--update-emoji', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--update-tests', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--doxygen-version', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--update-mcss', type=Path, default=None, help=argparse.SUPPRESS)  #
    args.add_argument(  # --xml and --html are the replacements for --xmlonly
        r'--xmlonly',
        action=r'store_true',
        help=argparse.SUPPRESS,  #
    )
    args.add_argument(r'--worker', action=r'store_true', help=argparse.SUPPRESS)  #
    # --git-tags passes this to every non-default tag worker, so feed.xml/sitemap.xml/404.html exist
    # exactly once, at the site root, rather than once per version advertising root-absolute URLs
    args.add_argument(r'--no-site-artefacts', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--post-build-only', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--output-dir', type=Path, default=Path.cwd(), help=argparse.SUPPRESS)  #
    args.add_argument(r'--temp-dir', type=Path, default=None, help=argparse.SUPPRESS)  #
    args.add_argument(r'--copy-config-to', type=Path, default=None, help=argparse.SUPPRESS)  #
    args.add_argument(r'--versions-in-navbar', action=r'store_true', help=argparse.SUPPRESS)  #
    args.add_argument(r'--keep-original-xml', action=r'store_true', help=argparse.SUPPRESS)  #
    args = args.parse_args()

    # --------------------------------------------------------------
    # --version
    # --------------------------------------------------------------

    if args.print_version:
        print(VERSION_STRING)
        return

    # --------------------------------------------------------------
    # --doxygen-version
    # --------------------------------------------------------------

    if args.doxygen_version:
        print(doxygen.version_string())
        return

    # --------------------------------------------------------------
    # --where
    # --------------------------------------------------------------

    if args.where:
        print(paths.PACKAGE)
        return

    # --------------------------------------------------------------
    # developer-only subcommands
    # --------------------------------------------------------------

    if args.update_mcss is not None:
        args.update_styles = True
        if args.update_fonts is None:
            args.update_fonts = True
        mcss.update_bundled_install(args.update_mcss)
    assert_existing_directory(paths.MCSS)
    assert_existing_file(Path(paths.MCSS, r'documentation/doxygen.py'))

    if args.update_fonts:
        args.update_styles = True
    if args.update_styles:
        css.regenerate_builtin_styles(use_cached_fonts=not args.update_fonts)

    if args.update_emoji:
        emoji.update_database_file()

    if args.update_tests:
        if not paths.TESTS.exists() or not paths.TESTS.is_dir():
            raise Exception(
                f'{paths.TESTS} did not exist or was not a directory (--update-tests is only for editable installations)'
            )
        subprocess.run(
            [sys.executable, str(Path(paths.TESTS, r'regenerate_tests.py')), *([r'-v'] if args.verbose else [])],
            check=True,
        )

    if (
        args.update_styles
        or args.update_fonts
        or args.update_emoji
        or args.update_tests
        or args.update_mcss is not None
    ):
        return

    if not args.worker:
        print(rf'{Fore.CYAN}{Style.BRIGHT}poxy{Style.RESET_ALL} v{VERSION_STRING}')

    if args.xmlonly:
        args.html = False
        args.xml = True

    # --------------------------------------------------------------
    # bug report invocation
    # --------------------------------------------------------------

    if args.bug_report:
        bug_report(args)
        return

    if args.launch and not args.html:
        raise Error(r'--launch needs HTML output')

    with ScopeTimer(r'All tasks', print_start=False, print_end=not args.worker):
        # --------------------------------------------------------------
        # multi-version invocation
        # --------------------------------------------------------------

        if args.git_tags:
            git_tags.build_all_versions(args)

        # --------------------------------------------------------------
        # regular invocation
        # --------------------------------------------------------------

        else:
            run(
                # named args:
                config_path=args.config,
                output_dir=args.output_dir,
                output_html=args.html,
                output_xml=args.xml,
                threads=args.threads,
                cleanup=not args.nocleanup,
                verbose=args.verbose,
                logger=True,  # stderr + stdout
                html_include=args.ppinclude,
                html_exclude=args.ppexclude,
                treat_warnings_as_errors=args.werror,
                theme=args.theme,
                copy_assets=not args.noassets,
                temp_dir=args.temp_dir,
                copy_config_to=args.copy_config_to,
                versions_in_navbar=args.versions_in_navbar,
                drafts=args.drafts,
                no_site_artefacts=args.no_site_artefacts,
                keep_original_xml=args.keep_original_xml,
                worker=args.worker,
                post_build_only=args.post_build_only,
            )

    if args.launch:
        open_in_browser(args.output_dir.resolve() / r'html' / r'index.html')


_TOML_ESCAPES = {'\\': r'\\', '"': r'\"', '\b': r'\b', '\t': r'\t', '\n': r'\n', '\f': r'\f', '\r': r'\r'}


def toml_string(value: str) -> str:
    out = []
    for c in str(value):
        esc = _TOML_ESCAPES.get(c)
        if esc is None and (c < ' ' or c == '\x7f'):
            esc = rf'\u{ord(c):04X}'
        out.append(c if esc is None else esc)
    return '"' + ''.join(out) + '"'


def blog_post_stem(date: datetime.date, title: str) -> str:
    """The 'YYYY-MM-DD_slug' name of a new post. Always parseable by blog.parse_post_stem."""
    # a wholly non-latin title (CJK, emoji, punctuation) slugifies to nothing, hence the fallback
    return rf'{date:%Y-%m-%d}_{slugify(title) or r"post"}'


def blog_post_path(blog_dir: Path, date: datetime.date, title: str, in_directory: bool) -> Path:
    """The path of a new post. This is an existing file only if that is a post with the same date and slug."""
    slug = slugify(title)
    file = Path(blog_dir, rf'{blog_post_stem(date, title)}.md')
    if in_directory:
        index = Path(blog_dir, rf'{date:%Y-%m-%d}', r'index.md')
        if not index.exists():
            return index
        slug = '' if slug == r'index' else slug
        file = index.with_name(rf'{slug or r"post"}.md')
    if slug:
        return file
    numbered = (file.with_name(rf'{file.stem}_{i}.md') for i in itertools.count(2))
    return next(f for f in itertools.chain([file], numbered) if not f.exists())


def blog_post_front_matter(title: str, date=None, draft=False, tags=None) -> str:
    lines = [r'+++', rf'title = {toml_string(title)}']
    if date is not None:
        lines.append(rf'date = {date:%Y-%m-%d}')
    if draft:
        lines.append(r'draft = true')
    if tags:
        lines.append(rf'tags = [{", ".join([toml_string(t) for t in tags])}]')
    lines.append(r'+++')
    return '\n'.join(lines) + '\n'


def split_tag_list(value) -> list:
    if not value:
        return []
    return [t for t in (t.strip() for t in str(value).split(r',')) if t]


def split_config_and_title(first, second):
    """Splits poxyblog's two optional positionals into (config, title).

    argparse fills the leftmost optional positional first, so a lone argument lands in 'config' even
    when it is really the title; only an existing directory or .toml file is taken as the config.
    """
    if second is not None:
        return first, second
    if first is None:
        return None, None
    path = Path(first)
    if path.is_dir() or (path.suffix.lower() == r'.toml' and path.is_file()):
        return first, None
    return None, first


def resolve_config_path(value):
    """Locates the poxy.toml governing a poxyblog invocation, or None when there isn't one."""
    if value is not None:
        return config.find_config(value)
    cwd = Path.cwd()
    candidates = [Path(d, c) for d in (cwd, *cwd.parents) for c in config.CONFIG_CANDIDATES]
    return next((c for c in candidates if c.is_file()), None)


def resolve_blog_dir(config_path):
    """Reads '[blog] dir' and resolves it relative to the config file, the way poxy itself does."""
    if config_path is None:
        return Path(Path.cwd(), r'blog')
    try:
        data = toml.loads(read_all_text_from_file(config_path))
    except Exception as exc:
        raise Error(rf'could not parse {config_path}: {str(exc)}') from exc
    blog_dir = coerce_path(config.Blog(data).dir)
    if not blog_dir.is_absolute():
        blog_dir = Path(config_path.parent, blog_dir)
    return blog_dir


def main_blog_post(invoker=True):
    """
    The entry point when the library is invoked as `poxyblog`.
    """
    if invoker:
        _invoker(main_blog_post, invoker=False)
        return

    args = argparse.ArgumentParser(
        description=r'Initializes a new blog post for Poxy sites.', formatter_class=argparse.RawTextHelpFormatter
    )
    args.add_argument(
        r'config',
        type=str,
        nargs='?',
        default=None,
        help='path to poxy.toml or a directory containing it\n(default: search upwards from .)',
    )
    args.add_argument(r'title', type=str, nargs='?', default=None, help=r'the title of the new blog post')  #
    args.add_argument(
        r'--tags',
        type=str,
        default=None,
        metavar=r'<a,b,c>',
        help=r'comma-separated list of tags for the new post',  #
    )
    args.add_argument(
        r'--date',
        type=str,
        default=None,
        metavar=r'<YYYY-MM-DD>',
        help=r'the date of the new post (default: today)',  #
    )
    args.add_argument(r'--draft', action=r'store_true', help=r'mark the new post as a draft')  #
    args.add_argument(
        r'--dir', action=r'store_true', help=r'create the post in a directory named for its date, so it can have media'
    )
    args.add_argument(r'--force', action=r'store_true', help=r'overwrite an existing post')  #
    args.add_argument(r'-v', r'--verbose', action=r'store_true', help=r"enable very noisy diagnostic output")  #
    args.add_argument(r'--version', action=r'store_true', help=r"print the version and exit", dest=r'print_version')  #
    args = args.parse_args()

    if args.print_version:
        print(VERSION_STRING)
        return

    print(rf'{Fore.CYAN}{Style.BRIGHT}poxyblog{Style.RESET_ALL} v{VERSION_STRING}')

    config_arg, title = split_config_and_title(args.config, args.title)

    if title is None:
        raise Error(r'no title was given')
    title = title.strip()
    if not title:
        raise Error(r'title cannot be blank')
    if re.search(r'[\r\n\v\f]', title) is not None:
        raise Error(r'title cannot contain newline characters')

    date = datetime.datetime.now().date()
    if args.date is not None:
        try:
            date = datetime.datetime.strptime(args.date.strip(), r'%Y-%m-%d').date()
        except ValueError as exc:
            raise Error(rf"could not parse date '{args.date}': expected YYYY-MM-DD") from exc

    config_path = resolve_config_path(config_arg)
    blog_dir = resolve_blog_dir(config_path)
    if blog_dir.exists() and not blog_dir.is_dir():
        raise Error(rf'{blog_dir} already exists and is not a directory')
    if blog_dir != Path(Path.cwd(), r'blog'):
        print(rf'Blog directory: {Style.BRIGHT}{blog_dir}{Style.RESET_ALL}')

    file = blog_post_path(blog_dir, date, title, in_directory=args.dir)

    if args.verbose:
        print(rf'Config: {config_path if config_path is not None else "(none found)"}')
        print(rf'Post: {file}')

    if file.exists():
        if not file.is_file():
            raise Error(rf'{file} already exists and is not a file')
        if not args.force:
            raise Error(rf'{file} already exists (use --force to overwrite it)')

    text = blog_post_front_matter(
        title, date=date if args.date is not None else None, draft=args.draft, tags=split_tag_list(args.tags)
    )
    try:
        file.parent.mkdir(exist_ok=True, parents=True)
        write_text(file, text)
    except OSError as exc:
        raise Error(rf'could not write {file}: {str(exc)}') from exc
    print(rf'Blog post file initialized: {file}')


if __name__ == '__main__':
    main()
