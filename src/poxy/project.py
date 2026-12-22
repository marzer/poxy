#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Everything relating to the 'project context' object that describes the project for which the documentation is being generated.
"""

import copy
import html
import os
import shutil
import sys

try:
    import pytomlpp as toml  # fast; based on toml++ (C++)  # pyright: ignore[reportMissingImports]
except ImportError:
    try:
        import tomllib as toml  # PEP 680
    except ImportError:
        import tomli as toml  # pyright: ignore[reportMissingImports]  # only installed on <3.11

import datetime
import itertools

from colorama import Fore, Style

from . import blog as blog_utils
from . import dox, doxygen, emoji, paths, repos
from .config import (
    CONFIG_CANDIDATES,
    Blog,
    CodeBlocks,
    FilteredInputs,
    Inputs,
    PostBuild,
    Sources,
    Warnings,
    assert_no_unexpected_keys,
    extract_kvps,
    read_strings,
)
from .defaults import Defaults
from .mdfilter import setext_to_atx, slugify, split_heading_label
from .schemas import *
from .utils import *
from .version import *


def thread_count(threads) -> int:
    cpus = os.cpu_count() or 1
    threads = int(threads) if threads is not None else 0
    if threads <= 0:
        return cpus
    return min(cpus, threads)


def cached_tagfile_path(source: str, now: datetime.datetime) -> Path:
    """Where the tagfile downloaded from source is cached for the current week."""
    year, week = now.isocalendar()[:2]
    return Path(paths.TEMP, rf'tagfile_{sha1(source)}_{year}_{week}.xml')


# =======================================================================================================================
# project context
# =======================================================================================================================


class Context:
    """
    The context object passed around during one invocation.
    """

    __config_schema = Schema(
        {
            Optional(r'aliases'): {str: str},
            Optional(r'author'): Stripped(str, name=r'author'),
            Optional(r'autolinks'): {str: str},
            Optional(r'badges'): {str: ValueOrArray(str, name=r'badges', length=2)},
            Optional(r'blog'): Blog.schema,
            Optional(r'changelog'): Or(str, bool),
            Optional(r'main_page'): Or(str, bool),
            Optional(r'code_blocks'): CodeBlocks.schema,
            Optional(r'cpp'): Or(str, int, error=r'cpp: expected string or integer'),
            Optional(r'defines'): {str: Or(str, int, bool)},  # legacy
            Optional(r'description'): Stripped(str, name=r'description'),
            Optional(r'examples'): FilteredInputs.schema,
            Optional(r'extra_files'): ValueOrArray(str, name=r'extra_files'),
            Optional(r'excluded_symbols'): ValueOrArray(str, name=r'excluded_symbols'),
            Optional(r'favicon'): Stripped(str, name=r'favicon'),
            Optional(r'generate_tagfile'): bool,
            Optional(r'github'): Stripped(str, name=r'github'),
            Optional(r'gitlab'): Stripped(str, name=r'gitlab'),
            Optional(r'twitter'): Stripped(str, name=r'twitter'),
            Optional(r'sponsor'): Stripped(str, name=r'sponsor'),
            Optional(r'html_header'): Stripped(str, name=r'html_header'),
            Optional(r'images'): Inputs.schema,
            Optional(r'implementation_headers'): {str: ValueOrArray(str)},
            Optional(r'inline_namespaces'): ValueOrArray(str, name=r'inline_namespaces'),
            Optional(r'internal_docs'): bool,
            Optional(r'jquery'): bool,
            Optional(r'license'): ValueOrArray(str, length=2, name=r'license'),
            Optional(r'lightbox'): bool,
            Optional(r'logo'): Stripped(str, name=r'logo'),
            Optional(r'macros'): {str: Or(str, int, bool)},
            Optional(r'meta_tags'): {str: Or(str, int)},
            Optional(r'name'): Stripped(str, name=r'name'),
            Optional(r'navbar'): ValueOrArray(str, name=r'navbar'),
            Optional(r'pages'): {
                str: {
                    Optional(r'title'): Stripped(str, name=r'pages.title'),
                    Optional(r'content'): Stripped(str, name=r'pages.content'),
                    Optional(r'url'): Stripped(str, name=r'pages.url'),
                    Optional(r'navbar'): bool,
                    Optional(r'required'): bool,
                    Optional(r'layout'): Or(r'full', r'inline'),  # pyright: ignore[reportArgumentType]
                    Optional(r'height'): Stripped(str, name=r'pages.height'),
                }
            },
            Optional(r'post'): PostBuild.schema,
            Optional(r'private_repo'): bool,
            Optional(r'robots'): bool,
            Optional(r'scripts'): ValueOrArray(str, name=r'scripts'),
            Optional(r'show_includes'): bool,
            Optional(r'site_url'): Stripped(str, name=r'site_url'),
            Optional(r'sitemap'): bool,
            Optional(r'sources'): Sources.schema,
            Optional(r'stylesheets'): ValueOrArray(str, name=r'stylesheets'),
            Optional(r'tagfiles'): {str: str},
            Optional(r'theme'): Or(r'dark', r'light', r'custom'),  # pyright: ignore[reportArgumentType]
            Optional(r'warnings'): Warnings.schema,
            Optional(r'dot'): bool,
        },
        ignore_extra_keys=True,
    )
    __namespace_qualified = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*::.+$")

    def is_verbose(self):
        return self.__verbose

    def __log(self, level, msg, indent=None):
        if msg is None:
            return
        msg = str(msg).strip('\r\n\v\f')
        if not msg:
            return
        if indent is not None:
            indent = str(indent)
        if indent:
            with io.StringIO() as buf:
                for line in msg.splitlines():
                    print(rf'{indent}{line}', file=buf, end='\n')
                log(self.logger, buf.getvalue(), level=level)
        else:
            log(self.logger, msg, level=level)

    def verbose(self, msg, indent=None):
        if self.__verbose:
            self.__log(logging.DEBUG, msg, indent=indent)

    def info(self, msg, indent=None):
        self.__log(logging.INFO, msg, indent=indent)

    def warning(self, msg, indent=None, fatal=True):
        # fatal=False suppresses --werror escalation, for warnings about deliberately-optional conditions
        if fatal and self.warnings.treat_as_errors:
            raise WarningTreatedAsError(msg)
        else:
            self.__log(logging.WARNING, rf'{Style.BRIGHT}{Fore.YELLOW}warning:{Style.RESET_ALL} {msg}', indent=indent)

    def verbose_value(self, name, val):
        if not self.__verbose:
            return
        with io.StringIO() as buf:
            print(rf'{name + ": ":<35}', file=buf, end='')
            if val is not None:
                if isinstance(val, dict):
                    if val:
                        rpad = 0
                        for k in val:
                            rpad = max(rpad, len(str(k)))
                        first = True
                        for k, v in val.items():
                            if not first:
                                print(f'\n{" ":<35}', file=buf, end='')
                            first = False
                            print(rf'{str(k):<{rpad}} => {v}', file=buf, end='')
                elif is_collection(val):
                    if val:
                        first = True
                        for v in val:
                            if not first:
                                print(f'\n{" ":<35}', file=buf, end='')
                            first = False
                            print(v, file=buf, end='')
                else:
                    print(val, file=buf, end='')
            self.verbose(buf.getvalue())

    def verbose_object(self, name, obj):
        if not self.__verbose:
            return
        if isinstance(obj, (tuple, list, dict)):
            self.verbose_value(name, obj)
        else:
            for k, v in obj.__dict__.items():
                self.verbose_value(rf'{name}.{k}', v)

    def __init__(
        self,  #
        config_path: typing.Optional[Path],
        output_dir: typing.Union[Path, str],
        output_html: bool,
        output_xml: bool,
        threads: int,
        cleanup: bool,
        verbose: bool,
        logger,
        html_include: typing.Optional[str],
        html_exclude: typing.Optional[str],
        treat_warnings_as_errors: typing.Optional[bool],
        theme: typing.Optional[str],
        copy_assets: bool,
        temp_dir: typing.Optional[Path] = None,
        copy_config_to: typing.Optional[Path] = None,
        versions_in_navbar: bool = False,
        drafts: typing.Optional[bool] = None,
        no_site_artefacts: bool = False,
        reset_output: bool = True,
        **kwargs,
    ):
        self.logger = logger
        self.__verbose = bool(verbose)
        self.output_html = bool(output_html)
        self.output_xml = bool(output_xml)
        self.cleanup = bool(cleanup)
        self.copy_assets = bool(copy_assets)
        self.verbose_logger = logger if self.__verbose else None
        self.versions_in_navbar = bool(versions_in_navbar)
        self.drafts = None if drafts is None else bool(drafts)
        self.no_site_artefacts = bool(no_site_artefacts)

        self.verbose_value(r'Context.output_html', self.output_html)
        self.verbose_value(r'Context.output_xml', self.output_xml)
        self.verbose_value(r'Context.cleanup', self.cleanup)

        self.threads = thread_count(threads)
        self.verbose_value(r'Context.threads', self.threads)

        # additional kwargs (experimental stuff etc)
        self.xml_v2 = bool(kwargs[r'xml_v2']) if r'xml_v2' in kwargs else False
        self.verbose_value(r'Context.xml_v2', self.xml_v2)

        # these are overridden/initialized elsewhere; they're here so duck-typing still quacks
        self.fixers: typing.Sequence = []
        self.compounds: dict = dict()
        self.compound_pages = dict()
        self.compound_kinds = set()
        self.has_macros = False

        # initial warning state; overwritten after the config is read.
        # set here first so 'treat_as_errors' behaves correctly for any pre-config warnings
        self.warnings = Warnings(None)
        if treat_warnings_as_errors is not None:
            self.warnings.treat_as_errors = bool(treat_warnings_as_errors)

        self.html_include = compile_user_regex(r'--ppinclude', str(html_include)) if html_include is not None else None
        self.html_exclude = compile_user_regex(r'--ppexclude', str(html_exclude)) if html_exclude is not None else None

        if sys.version_info >= (3, 11):
            self.now = datetime.datetime.now(datetime.UTC).replace(microsecond=0)
        else:
            self.now = datetime.datetime.utcnow().replace(microsecond=0, tzinfo=datetime.timezone.utc)

        self.verbose_value(r'dirs.PACKAGE', paths.PACKAGE)
        self.verbose_value(r'dirs.CSS', paths.CSS)
        self.verbose_value(r'dirs.GENERATED', paths.GENERATED)
        self.verbose_value(r'dirs.FONTS', paths.FONTS)
        self.verbose_value(r'dirs.IMG', paths.IMG)
        self.verbose_value(r'dirs.JS', paths.JS)
        self.verbose_value(r'dirs.MCSS', paths.MCSS)
        self.verbose_value(r'dirs.TEMP', paths.TEMP)
        self.verbose_value(r'doxygen.path()', doxygen.path())

        # resolve paths
        if 1:
            # output
            if output_dir is None:
                output_dir = Path.cwd()
            self.output_dir = coerce_path(output_dir).resolve()
            self.verbose_value(r'Context.output_dir', self.output_dir)
            assert self.output_dir.is_absolute()

            # config path
            self.config_path = Path(r'poxy.toml').resolve()
            if config_path is not None:
                self.config_path = coerce_path(config_path).resolve()
                if self.config_path.is_dir():
                    for candidate in CONFIG_CANDIDATES:
                        candidate_path = self.config_path / candidate
                        if candidate_path and candidate_path.is_file():
                            self.config_path = candidate_path
                            break
                if not self.config_path.is_file():
                    raise Error(rf"Config '{self.config_path}' did not exist or was not a file")
            if copy_config_to is not None and self.config_path.is_file():
                copy_file(self.config_path, copy_config_to)
            assert self.config_path.is_absolute()
            self.verbose_value(r'Context.config_path', self.config_path)

            # input dir
            self.input_dir = self.config_path.parent
            self.verbose_value(r'Context.input_dir', self.input_dir)
            assert_existing_directory(self.input_dir)
            assert self.input_dir.is_absolute()

            # root temp dir for this run
            if temp_dir is not None:
                self.temp_dir = Path(temp_dir).absolute()
            else:
                self.temp_dir = paths.TEMP / 'contexts' / temp_dir_name_for(self.input_dir)
            self.verbose_value(r'Context.temp_dir', self.temp_dir)
            assert self.temp_dir.is_absolute()

            # temp pages dir
            self.temp_pages_dir = Path(self.temp_dir, r'pages')
            self.verbose_value(r'Context.pages_dir', self.temp_pages_dir)
            assert self.temp_pages_dir.is_absolute()

            # temp xml output path used by doxygen
            self.temp_xml_dir = Path(self.temp_dir, r'xml')
            self.temp_original_xml_dir = Path(self.temp_dir, r'xml_original')
            self.verbose_value(r'Context.temp_xml_dir', self.temp_xml_dir)
            self.verbose_value(r'Context.temp_original_xml_dir', self.temp_original_xml_dir)
            assert self.temp_xml_dir.is_absolute()
            assert self.temp_original_xml_dir.is_absolute()

            # xml output path (--xml)
            self.xml_dir = Path(self.output_dir, r'xml')
            self.verbose_value(r'Context.xml_dir', self.xml_dir)
            assert self.xml_dir.is_absolute()

            # html output path (--html)
            self.html_dir = Path(self.output_dir, r'html')
            self.verbose_value(r'Context.html_dir', self.html_dir)
            assert self.html_dir.is_absolute()

            # assets subdir in html output
            self.assets_dir = Path(self.html_dir, r'poxy')
            self.verbose_value(r'Context.assets_dir', self.assets_dir)
            assert self.assets_dir.is_absolute()

            # delete leftovers from previous run and initialize temp dirs
            delete_directory(self.temp_dir, logger=self.verbose_logger)
            # --post-build-only keeps existing output (it runs against it)
            if reset_output:
                delete_directory(self.xml_dir, logger=self.verbose_logger)
                delete_directory(self.html_dir, logger=self.verbose_logger)
            self.temp_dir.mkdir(exist_ok=True, parents=True)
            self.temp_pages_dir.mkdir(exist_ok=True, parents=True)

            # temp doxyfile path
            self.doxyfile_path = Path(self.temp_dir, rf'Doxyfile')
            self.verbose_value(r'Context.doxyfile_path', self.doxyfile_path)
            assert self.doxyfile_path.is_absolute()

            # temp m.css config path
            self.mcss_conf_path = Path(self.temp_dir, r'conf.py')
            self.verbose_value(r'Context.mcss_conf_path', self.mcss_conf_path)
            assert self.mcss_conf_path.is_absolute()

            # misc
            self.cppref_tagfile = coerce_path(paths.PACKAGE, r'cppreference-doxygen-web.tag.xml').resolve()
            self.verbose_value(r'Context.cppref_tagfile', self.cppref_tagfile)
            assert_existing_file(self.cppref_tagfile)
            assert self.cppref_tagfile.is_absolute()

        try:
            # read + check config
            self.__read_config(theme, treat_warnings_as_errors)
            # init emoji db
            self.emoji = emoji.Database()
        except BaseException:
            # __exit__ is not called when __init__ raises
            if self.cleanup:
                delete_directory(self.temp_dir, logger=self.verbose_logger)
            raise

    def __read_config(self, theme, treat_warnings_as_errors):
        self.__extra_files: list[tuple[Path, str]] = []  # (source, path in the html output)
        self.__badges: list[tuple[str, str, str]] = []  # (text, image uri, link uri)

        config = dict()
        if self.config_path.exists():
            assert_existing_file(self.config_path)
            try:
                config = toml.loads(read_all_text_from_file(self.config_path, logger=self.logger))
            except toml.TOMLDecodeError as exc:
                raise Error(rf'could not parse {self.config_path}: {exc}') from exc
        config = assert_no_unexpected_keys(config, self.__config_schema.validate(config))

        self.warnings = Warnings(config)
        if treat_warnings_as_errors is not None:
            self.warnings.treat_as_errors = bool(treat_warnings_as_errors)
        self.verbose_object(r'Context.warnings', self.warnings)

        self.post_build = PostBuild(config)
        self.verbose_object(r'Context.post_build', self.post_build)

        self.__read_project_info(config)
        self.__read_cpp_version(config)
        self.__read_theme(config, theme)
        self.__read_pages(config)
        self.__read_custom_pages(config)
        self.__read_blog(config)
        self.__read_inputs(config)
        self.__read_dot(config)
        self.__read_navbar(config)
        self.__read_macros(config)
        self.__read_autolinks(config)
        self.__read_aliases(config)
        self.__read_badges(config)
        self.__read_extra_files(config)
        self.__read_misc_options(config)

    def __option(self, config, name: str, default):
        value = config.get(name, default)
        self.verbose_value(rf'Context.{name}', value)
        return value

    def __add_extra_file(self, file: typing.Union[Path, str], output_name: typing.Optional[str] = None):
        self.__extra_files.append((Path(file), output_name or Path(file).name))

    def __add_internal_asset(self, file: typing.Union[Path, str]) -> str:
        """Adds a file that is part of poxy, and returns the path of it in the html output."""
        path = Path(file)
        output_name = rf'poxy/{path.name}'
        if self.copy_assets:
            if not path.is_absolute():
                for dir in (paths.FONTS, paths.GENERATED, paths.JS, paths.IMG):
                    if (dir / path).exists():
                        path = dir / path
                        break
            assert_existing_file(path)
            self.__add_extra_file(path, output_name)
        return output_name

    def __read_project_info(self, config):
        self.name = self.__option(config, r'name', r'')  # PROJECT_NAME
        self.author = self.__option(config, r'author', r'')
        self.description = self.__option(config, r'description', r'')  # PROJECT_BRIEF

        # license
        self.license = None
        if r'license' in config:
            spdx = config[r'license'][0].strip(" \t-._:")
            uri = config[r'license'][1].strip() if len(config[r'license']) == 2 else r''
            if spdx:
                self.license = {r'spdx': spdx, r'uri': uri}
                badge = re.sub(r'(?:[.]0+)+$', '', spdx.lower())  # trailing .0, .0.0 etc
                badge = badge.strip(' \t-._:')  # leading + trailing junk
                badge = re.sub(r'[:;!@#$%^&*\\|/,.<>?`~\[\]{}()_+\-= \t]+', '_', badge)  # internal junk
                badge = Path(paths.IMG, rf'poxy-badge-license-{badge}.svg')
                self.verbose(rf"Finding badge SVG for license '{spdx}'...")
                if badge.exists():
                    self.verbose(rf'Badge file found at {badge}')
                    self.__badges.append((spdx, self.__add_internal_asset(badge), uri))
        self.verbose_value(r'Context.license', self.license)

        # repository (github, gitlab, etc)
        self.private_repo = self.__option(config, r'private_repo', False)
        self.repo = None
        for TYPE in repos.TYPES:
            if TYPE.KEY not in config:
                continue
            self.verbose_value(rf'Context.{TYPE.KEY}', config[TYPE.KEY])
            try:
                self.repo = TYPE(config[TYPE.KEY])
            except Error as err:
                raise Error(rf'{TYPE.KEY}: {err}') from err
            self.verbose_value(rf'Context.repo', self.repo)
            if not self.private_repo and self.repo.release_badge_uri:
                self.__badges.append((r'Releases', self.repo.release_badge_uri, self.repo.releases_uri))

        self.twitter = self.__option(config, r'twitter', r'')
        self.sponsorship_uri = config.get(r'sponsor', r'')
        self.verbose_value(r'Context.sponsorship_uri', self.sponsorship_uri)

    def __read_cpp_version(self, config):
        # the default is the newest standard that is at least two years old
        default = max(int(self.now.year) - 2, 2011)
        default -= (default - 2011) % 3
        version = str(config.get(r'cpp', r'')).lstrip('0 \t').rstrip() or default
        try:
            version = int(version)
        except ValueError:
            version = -1
        short = version - 2000 if version > 2000 else version
        if version in (1998, 98):
            self.cpp = 1998
        elif short in (3, *range(11, 300, 3)):
            self.cpp = 2000 + short
        else:
            raise Error(rf"cpp: '{config['cpp']}' is not a valid cpp standard version")
        self.verbose_value(r'Context.cpp', self.cpp)

        short_version = str(self.cpp)[2:]
        badge = self.__add_internal_asset(rf'poxy-badge-c++{short_version}.svg')
        self.__badges.append((rf'C++{short_version}', badge, r'https://en.cppreference.com/w/cpp/compiler_support'))

    def __read_theme(self, config, theme):
        self.logo = Path(self.input_dir, config[r'logo']).resolve() if config.get(r'logo') else None
        self.verbose_value(r'Context.logo', self.logo)

        # favicon (M_FAVICON)
        self.favicon = None
        if r'favicon' not in config:
            favicon = Path(self.input_dir, r'favicon.ico')
            self.favicon = favicon if favicon.is_file() else None
        elif config[r'favicon']:
            self.favicon = Path(self.input_dir, config[r'favicon']).resolve()
        if self.favicon:
            self.__add_extra_file(self.favicon)
        self.verbose_value(r'Context.favicon', self.favicon)

        # theme (HTML_EXTRA_STYLESHEETS, M_THEME_COLOR)
        self.theme = theme if theme is not None else config.get(r'theme', r'dark')
        self.verbose_value(r'Context.theme', self.theme)

        def user_assets(option) -> list[str]:
            hrefs = []
            for file in read_strings(config, option):
                if is_uri(file):
                    hrefs.append(file)
                else:
                    self.__add_extra_file(file)
                    hrefs.append(Path(file).name)
            return hrefs

        # stylesheets (HTML_EXTRA_STYLESHEETS)
        self.stylesheets = []
        if self.theme != r'custom':
            self.stylesheets.append(self.__add_internal_asset(paths.GENERATED / r'poxy.css'))
        self.stylesheets += user_assets(r'stylesheets')
        self.verbose_value(r'Context.stylesheets', self.stylesheets)

        # scripts
        self.scripts = []
        if config.get(r'jquery'):
            self.scripts.append(self.__add_internal_asset(enumerate_files(paths.JS, any=r'jquery*.js')[0]))
        self.scripts.append(self.__add_internal_asset(paths.JS / r'poxy.js'))
        self.scripts += user_assets(r'scripts')
        self.verbose_value(r'Context.scripts', self.scripts)

    def __read_dot(self, config):
        # dot tool (HAVE_DOT)
        dot_exe = shutil.which(r'dot') if config.get(r'dot', True) else None
        self.dot = bool(dot_exe)
        if self.dot:
            self.info(rf'Found dot: {dot_exe}')
        elif config.get(r'dot'):
            self.warning('dot: set to true, but no dot executable could be found on the PATH')

    def __read_macros(self, config):
        # macros (PREDEFINED)
        self.macros = copy.deepcopy(Defaults.macros)
        for table in (r'defines', r'macros'):
            self.macros.update(
                extract_kvps(
                    config,
                    table,
                    value_getter=lambda v: (r'true' if v else r'false') if isinstance(v, bool) else str(v),
                    allow_blank_values=True,
                )
            )

        self.code_blocks = CodeBlocks(config, self.macros)  # printed in run.py post-xml

        cpp_defs = dict()
        for version, macros in sorted(Defaults.cpp_builtin_macros.items()):
            if version <= self.cpp:
                cpp_defs.update(macros)
        self.macros.update(sorted(cpp_defs.items()))
        self.verbose_value(r'Context.macros', self.macros)

    def __read_autolinks(self, config):
        autolinks = list(Defaults.autolinks.items())
        for pattern, uri in config.get(r'autolinks', {}).items():
            uri = uri.strip()
            if pattern.strip() and uri:
                compile_user_regex(r'autolinks', pattern, embedded=True)
                autolinks.append((pattern, uri))
        autolinks.sort(
            key=lambda v: (
                self.__namespace_qualified.fullmatch(v[0]) is None,
                v[0].find(r'std::') == -1,
                -len(v[0]),
                v[0],
            )
        )
        self.autolinks = tuple(autolinks)
        self.any_groupless_autolink: typing.Optional[re.Pattern] = None  # compiled by the xml stage
        self.verbose_value(r'Context.autolinks', self.autolinks)

    def __read_aliases(self, config):
        # aliases (ALIASES)
        self.aliases = copy.deepcopy(Defaults.aliases)
        for name, value in config.get(r'aliases', {}).items():
            alias = name.strip()
            if not alias:
                continue
            if alias in self.aliases:
                raise Error(rf'aliases.{name}: cannot override a built-in alias')
            self.aliases[alias] = value
        self.verbose_value(r'Context.aliases', self.aliases)

    def __read_badges(self, config):
        # badges for index.html banner
        user_badges = []
        for text, uris in config.get(r'badges', {}).items():
            text = text.strip()
            image_uri = uris[0].strip()
            anchor_uri = uris[1].strip() if len(uris) > 1 else r''
            if text and image_uri:
                user_badges.append((text, image_uri, anchor_uri))
        user_badges.sort(key=lambda b: b[0])
        self.badges = tuple(self.__badges + user_badges)
        self.verbose_value(r'Context.badges', self.badges)

    def __read_extra_files(self, config):
        # extra_files (HTML_EXTRA_FILES)
        for file in read_strings(config, r'extra_files'):
            self.__add_extra_file(file)
        # so users can use the icons if they wish
        for file in enumerate_files(paths.IMG, all=r'poxy-icon-*.svg', recursive=False):
            self.__add_internal_asset(file)

        self.extra_files = {}
        for path, output_name in remove_duplicates(self.__extra_files):
            if not path.is_absolute():
                path = Path(self.input_dir, path).resolve()
            if not path.is_file():
                raise Error(rf'extra_files: {path} did not exist or was not a file')
            if output_name in self.extra_files:
                raise Error(rf'extra_files: Multiple files with the name {output_name}')
            self.extra_files[output_name] = path
        self.verbose_value(r'Context.extra_files', self.extra_files)

    def __read_pages(self, config):
        self.source_excludes = set()
        self.changelog = self.__read_page(
            config, r'changelog', (r'CHANGELOG', r'CHANGES', r'HISTORY'), temp_name=r'poxy_changelog.dox'
        )
        # USE_MDFILE_AS_MAINPAGE
        self.main_page = self.__read_page(
            config, r'main_page', (r'README', r'HOME', r'MAINPAGE', r'INDEX'), temp_name=r'poxy_main_page.md'
        )

    def __read_page(self, config, option: str, names: typing.Sequence[str], temp_name: str) -> typing.Optional[Path]:
        """Finds the file for an option that is a path or a boolean, and returns the path of a temporary copy."""
        value = config.get(option, False)
        page = None
        if value is True:
            page = self.__find_file_in_repo(names)
            if page is None:
                self.warning(
                    rf'{option}: Option was set to true but no file with a known {option} file name could be found! Consider using an explicit path.'
                )
        elif value is not False:
            page = Path(self.input_dir, value)
            if not page.is_file():
                raise Error(rf'{option}: {value} did not exist or was not a file')
        if page is not None:
            self.source_excludes.add(page)
            temp_path = Path(self.temp_pages_dir, temp_name)
            copy_file(page, temp_path, logger=self.verbose_logger)
            page = temp_path
        self.verbose_value(rf'Context.{option}', page)
        return page

    def __find_file_in_repo(self, names: typing.Sequence[str]) -> typing.Optional[Path]:
        """Searches the config directory and its parents, up to the root of the repository."""
        for dir in (self.input_dir, *self.input_dir.parents):
            for name, extension in itertools.product(names, (r'.md', r'.txt', r'')):
                for file in (Path(dir, name + extension), Path(dir, name.lower() + extension)):
                    if file.is_file() and file.stat().st_size <= 1024 * 1024 * 2:
                        return file
            if (dir / r'.git').exists():
                break
        return None

    def __read_custom_pages(self, config):
        # custom iframe-hosting pages (config option 'pages'). each becomes a synthetic @page whose body
        # is an <iframe> embedding either a bundled local file/directory or an external url, rendered
        # inside the normal poxy chrome. content is bundled into html/<id>/ by run.py.
        self.custom_pages = []
        if r'pages' not in config or not isinstance(config[r'pages'], dict):
            return
        keys_by_id = {}
        for key in config[r'pages']:
            page = config[r'pages'][key] or {}
            page_id = re.sub(r'[^a-zA-Z0-9_]+', r'_', str(key)).strip(r'_').lower()
            if not page_id:
                raise Error(rf'pages: invalid page name {key!r}')
            if re.match(r'^[0-9]', page_id):
                page_id = rf'page_{page_id}'
            if page_id in keys_by_id:
                raise Error(rf'pages: {keys_by_id[page_id]!r} and {key!r} would both be written to {page_id}.html')
            keys_by_id[page_id] = key
            title = str(page.get(r'title') or key).strip()
            content = str(page.get(r'content') or '').strip()
            url = str(page.get(r'url') or '').strip()
            if bool(content) == bool(url):
                raise Error(rf'pages.{key}: exactly one of "content" or "url" must be set')
            layout = str(page.get(r'layout') or r'full').strip()
            height = str(page.get(r'height') or '').strip()
            navbar = bool(page.get(r'navbar', True))
            required = bool(page.get(r'required', True))

            content_src = None
            if url:
                src = url
            else:
                content_src = Path(self.input_dir, content).resolve()
                if not content_src.exists():
                    if required:
                        raise Error(rf'pages.{key}: content path {content!r} did not exist')
                    # optional page whose content is missing (e.g. a report not generated this build): skip it
                    self.warning(rf'pages.{key}: skipping, content path {content!r} does not exist', fatal=False)
                    continue
                src = rf'{page_id}/index.html' if content_src.is_dir() else rf'{page_id}/{content_src.name}'

            classes = rf'poxy-iframe poxy-iframe-{layout}'
            style = rf' style="height: {html.escape(height, quote=True)}"' if (layout == r'inline' and height) else ''
            iframe = (
                rf'<iframe class="{classes}" src="{html.escape(src, quote=True)}"'
                rf' title="{html.escape(title, quote=True)}"{style}></iframe>'
            )
            # emit a .dox (not .md) page: markdown pages get a version-dependent 'md_<file>' id prefix,
            # whereas '@page <id>' in a .dox reliably names the output <id>.html on every doxygen version
            dox = f'/** @page {page_id} {title}\n\n@htmlonly\n{iframe}\n@endhtmlonly\n*/\n'
            write_text(Path(self.temp_pages_dir, rf'poxy_page_{page_id}.dox'), dox)

            self.custom_pages.append({r'id': page_id, r'title': title, r'navbar': navbar, r'content_src': content_src})
        self.verbose_value(r'Context.custom_pages', self.custom_pages)

    def __read_blog(self, config):
        # after __read_custom_pages so page id collisions are detectable, before __read_inputs so the
        # .dox files this writes into temp_pages_dir are picked up as sources
        self.blog = Blog(config)
        self.blog_posts = []
        self.blog_pages = {}
        self.blog_tags = {}
        self.blog_dir = Path(self.input_dir, self.blog.dir)
        self.verbose_value(r'Context.blog_dir', self.blog_dir)

        if not self.blog.enabled or not self.blog_dir.is_dir():
            self.blog_files = []
            return

        taken = {p[r'id']: rf'pages.{p["id"]}' for p in self.custom_pages}
        drafts = self.drafts if self.drafts is not None else self.blog.drafts

        posts = []
        for source, post_dir in blog_utils.enumerate_posts(self.blog_dir):
            # doxygen must not read the markdown itself, and that includes a draft that is not published
            self.source_excludes.add(source)
            if post_dir:
                # the directory is the date alone, so its index.md has no name part and lands on the bare date
                date, _ = blog_utils.parse_post_stem(post_dir.name)
                name_part = '' if source.stem.lower() == r'index' else source.stem
            else:
                date, name_part = blog_utils.parse_post_stem(source.stem)
            text = read_all_text_from_file(source, logger=self.verbose_logger)
            if blog_utils.has_yaml_front_matter(text):
                raise Error(rf'{source}: front matter must be TOML fenced by +++, not YAML fenced by ---')
            front_matter_text, body = blog_utils.split_front_matter(text)
            meta = blog_utils.parse_front_matter(front_matter_text, source) if front_matter_text else {}

            if bool(meta.get(r'draft', False)) and not drafts:
                continue

            # normalise before either extractor runs, so a setext H1 names the post too
            body = setext_to_atx(body)
            date = meta.get(r'date', date)
            title = meta.get(r'title') or self.__blog_title_from_body(body) or name_part
            if not title:
                raise Error(rf'{source}: post has no title; give it one in front matter or as a leading heading')
            # deliberately not the title: a url must not move because prose was revised
            slug = slugify(str(meta.get(r'slug') or name_part))
            tags = self.__dedupe_tags(coerce_collection(meta.get(r'tags', [])))

            aliases = []
            for value in coerce_collection(meta.get(r'aliases', [])):
                stem = blog_utils.alias_stem(str(value))
                if not stem:
                    raise Error(rf'{source}: alias "{value}" is not a usable page name')
                if stem not in aliases:
                    aliases.append(stem)

            description = str(meta.get(r'description') or '').strip()
            posts.append(
                {
                    r'id': blog_utils.post_id(date, slug),
                    r'title': title,
                    r'date': date,
                    r'slug': slug,
                    r'source': source,
                    r'dir': post_dir,
                    r'draft': bool(meta.get(r'draft', False)),
                    r'tags': tags,
                    r'description': description,
                    r'excerpt': description or blog_utils.extract_excerpt(body),
                    r'aliases': aliases,
                    r'assets': blog_utils.post_assets(post_dir),
                    r'asset_dir': blog_utils.post_output_dir(post_dir.name) if post_dir else '',
                    r'body': body,  # popped below; the records cross a process pool, so it does not travel
                }
            )

        if not posts:
            self.blog_files = []
            return

        # newest first, tiebroken on the post id: every directory-form post has the source name
        # 'index.md', so that would not order them at all
        posts.sort(key=lambda p: (p[r'date'], p[r'id']), reverse=True)

        for post in posts:
            if post[r'id'] in taken:
                raise Error(rf'blog: post {post["source"]} collides with {taken[post["id"]]} (both are "{post["id"]}")')
            taken[post[r'id']] = str(post[r'source'])
            body = blog_utils.rewrite_asset_links(post.pop(r'body'), post[r'assets'], post[r'asset_dir'])
            text = dox.markdown_to_dox(body, post[r'id'], post[r'title'], brief=post[r'description'], footer_nav=True)
            write_text(Path(self.temp_pages_dir, rf'poxy_blog_{post["id"]}.dox'), text)
            self.blog_pages[rf'{post["id"]}.html'] = post

        if self.blog.id in taken:
            raise Error(
                rf'blog: index id "{self.blog.id}" collides with {taken[self.blog.id]} (see the blog.id option)'
            )
        self.blog_tags = blog_utils.collect_tags(posts) if self.blog.tags else {}
        if self.blog_tags and r'blog_tags' in taken:
            raise Error(rf'blog: the tag index id "blog_tags" collides with {taken[r"blog_tags"]}')
        for slug, tag in self.blog_tags.items():
            page_id = blog_utils.tag_page_id(slug)
            if page_id in taken:
                raise Error(rf'blog: tag page "{page_id}" collides with {taken[page_id]}')
            taken[page_id] = rf'blog tag "{tag["display"]}"'

        self.__write_blog_index(posts)
        if self.blog_tags:
            self.__write_blog_tag_pages()

        self.blog_posts = posts
        self.blog_files = [(p[r'source'], p[r'date']) for p in posts]
        self.verbose_value(r'Context.blog_posts', [p[r'id'] for p in posts])
        self.verbose_value(r'Context.blog_tags', list(self.blog_tags.keys()))

    @classmethod
    def __dedupe_tags(cls, tags) -> list:
        # keyed on the slug, so 'C++' and 'c++' do not become two chips pointing at one page
        seen = set()
        out = []
        for tag in tags:
            tag = str(tag).strip()
            slug = slugify(tag)
            if not tag or not slug or slug in seen:
                continue
            seen.add(slug)
            out.append(tag)
        return out

    @classmethod
    def __blog_title_from_body(cls, body: str) -> str:
        m = re.match(r'\A\s*#[ \t]+(.+?)[ \t]*$', body, re.M)
        return split_heading_label(m[1])[0] if m else ''

    def __write_blog_index(self, posts):
        lines = [rf'/// @page {self.blog.id} {self.blog.title}', r'///']
        for post in posts:
            lines.append(rf'/// - {post["date"]:%Y-%m-%d} @subpage {post["id"]}')
        # last, so the tag index sits after every post in the footer's prev/next ordering
        if self.blog_tags:
            lines += [r'///', r'/// @subpage blog_tags']
        write_text(Path(self.temp_pages_dir, r'poxy_blog_index.dox'), '\n'.join(lines) + '\n')

    def __write_blog_tag_pages(self):
        # tag pages @ref their posts instead of @subpage-ing them: a post's parent is already the blog
        # index, and a second parent breaks doxygen's prev/next ordering
        if r'blog_tags' == self.blog.id:
            raise Error(r'blog: the tag index id "blog_tags" collides with the blog index (see the blog.id option)')

        # a plain @subpage list, restyled into a row of tag chips by the BlogPosts fixer. emitting the
        # chip markup here does not work: doxygen strips class attributes off html in a doc comment
        index = [rf'/// @page blog_tags Tags', r'///']
        index += [rf'/// - @subpage {blog_utils.tag_page_id(slug)}' for slug in self.blog_tags]
        write_text(Path(self.temp_pages_dir, r'poxy_blog_tags.dox'), '\n'.join(index) + '\n')

        for slug, tag in self.blog_tags.items():
            page_id = blog_utils.tag_page_id(slug)
            lines = [rf'/// @page {page_id} Posts tagged "{tag["display"]}"', r'///']
            for post in tag[r'posts']:
                lines.append(rf'/// - {post["date"]:%Y-%m-%d} @ref {post["id"]}')
            write_text(Path(self.temp_pages_dir, rf'poxy_blog_tag_{slug}.dox'), '\n'.join(lines) + '\n')

    def __read_inputs(self, config):
        # sources (INPUT, FILE_PATTERNS, STRIP_FROM_PATH, STRIP_FROM_INC_PATH, EXTRACT_ALL)
        #
        # every generated page is named individually rather than left to the temp dir's own glob, because
        # doxygen applies FILE_PATTERNS to a directory but not to a file it was handed explicitly. a
        # 'sources.patterns' without '*.dox' would otherwise drop the blog and the custom pages entirely.
        # NB this requires the generators above to have already run, which is why they do
        generated_pages = sorted(f for f in self.temp_pages_dir.iterdir() if f.is_file())
        self.sources = Sources(
            config,
            r'sources',
            self.input_dir,
            additional_inputs=(*generated_pages, self.changelog, self.main_page),
            additional_strip_paths=(self.temp_pages_dir,),
        )
        self.verbose_object(r'Context.sources', self.sources)

        # images (IMAGE_PATH)
        self.images = Inputs(
            config, r'images', self.input_dir, additional_recursive_inputs=[self.blog_dir if self.blog_files else None]
        )
        self.verbose_object(r'Context.images', self.images)

        # examples (EXAMPLES_PATH, EXAMPLE_PATTERNS)
        self.examples = FilteredInputs(
            config,
            r'examples',
            self.input_dir,
            additional_recursive_inputs=[self.blog_dir if self.blog_files else None],
        )
        self.verbose_object(r'Context.examples', self.examples)

        # tagfiles (TAGFILES)
        self.tagfiles: typing.Dict[typing.Union[Path, str], typing.Tuple[Path, str]] = {
            self.cppref_tagfile: (self.cppref_tagfile, r'http://en.cppreference.com/w/')
        }
        self.unresolved_tagfiles = False
        # blank values are allowed: a github:// source may omit its dest to auto-resolve the Pages URL
        for k, v in extract_kvps(config, 'tagfiles', allow_blank_values=True).items():
            source = str(k)
            dest = str(v)
            if not source:
                continue
            # a non-github source with a blank dest is still an error (it has no way to resolve one)
            if not dest and not is_github_uri(source):
                raise Error(rf'tagfiles.{source}: values cannot be blank')
            # github:// sources resolve via the authenticated API; an empty dest is allowed (the Pages URL
            # is auto-resolved during preprocess_tagfiles)
            if is_github_uri(source):
                self.tagfiles[source] = (cached_tagfile_path(source, self.now), dest)
                self.unresolved_tagfiles = True
            elif source and dest:
                if is_uri(source):
                    self.tagfiles[source] = (cached_tagfile_path(source, self.now), dest)
                    self.unresolved_tagfiles = True
                else:
                    source = Path(self.input_dir, source).resolve()
                    if not source.is_file():
                        raise Error(rf'tagfiles: {source} did not exist or was not a file')
                    self.tagfiles[str(source)] = (source, dest)
        self.verbose_value(r'Context.tagfiles', self.tagfiles)

    def __read_navbar(self, config):
        # navbar
        if 1:
            # initialize
            self.navbar = read_strings(config, r'navbar') if r'navbar' in config else [*Defaults.navbar]

            # expand 'default' and 'all'
            new_navbar = []
            for link in self.navbar:
                if link == r'all':
                    new_navbar += [*Defaults.navbar_all]
                elif link == r'default':
                    new_navbar += [*Defaults.navbar]
                else:
                    new_navbar.append(link)
            self.navbar = new_navbar

            # normalize aliases
            for i in range(len(self.navbar)):
                if self.navbar[i] == r'annotated':  # 'annotated' is doxygen-speak for 'classes'
                    self.navbar[i] = r'classes'
                elif self.navbar[i] == r'modules':  # 'modules' is doxygen-speak for 'groups'
                    self.navbar[i] = r'groups'
                elif self.navbar[i] == r'repository':
                    self.navbar[i] = r'repo'
                elif self.navbar[i] in (r'sponsorship', r'funding', r'fund'):
                    self.navbar[i] = r'sponsor'

            # custom pages with navbar=true (appended after the content links, before repo/theme)
            for page in self.custom_pages:
                if page[r'navbar']:
                    self.navbar.append(rf'<a href="{page["id"]}.html">{html.escape(page["title"])}</a>')

            # blog index. emitted as a raw anchor so it needs no NAVBAR_TO_KIND entry
            blog_link = rf'<a href="{self.blog.id}.html">{html.escape(self.blog.title)}</a>'
            if self.blog_posts and not self.blog.navbar:
                self.navbar = [blog_link if link == r'blog' else link for link in self.navbar]
            self.navbar = [link for link in self.navbar if link != r'blog']
            if self.blog_posts and self.blog.navbar:
                self.navbar.append(blog_link)

            # version switcher
            if self.versions_in_navbar and r'version' not in self.navbar:
                self.navbar.append(r'version')
            while not self.versions_in_navbar and r'version' in self.navbar:
                self.navbar.remove(r'version')

            # twitter
            if self.twitter and r'twitter' not in self.navbar:
                self.navbar.append(r'twitter')
            while not self.twitter and r'twitter' in self.navbar:
                self.navbar.remove(r'twitter')

            # repo logic
            if not self.repo:
                for KEY in (r'repo', *repos.KEYS):
                    while KEY in self.navbar:
                        self.navbar.remove(KEY)
            else:
                # remove repo buttons matching an uninstantiated repo type
                for TYPE in repos.TYPES:
                    if not isinstance(self.repo, TYPE) and TYPE.KEY in self.navbar:
                        self.navbar.remove(TYPE.KEY)
                # sub all remaining repo key aliases for simply 'repo'
                for i in range(len(self.navbar)):
                    if self.navbar[i] in repos.KEYS:
                        self.navbar[i] = r'repo'
                # add a repo button to the end if none was present
                if r'repo' not in self.navbar:
                    self.navbar.append(r'repo')

            # sponsor
            if self.sponsorship_uri and r'sponsor' not in self.navbar:
                self.navbar.append(r'sponsor')
            while not self.sponsorship_uri and r'sponsor' in self.navbar:
                self.navbar.remove(r'sponsor')

            # theme logic
            if self.theme != r'custom' and r'theme' not in self.navbar:
                self.navbar.append(r'theme')
            while self.theme == r'custom' and r'theme' in self.navbar:
                self.navbar.remove(r'theme')

            # remove duplicates (working right-to-left)
            self.navbar.reverse()
            self.navbar = remove_duplicates(self.navbar)
            self.navbar.reverse()
            self.navbar = tuple(self.navbar)

            self.verbose_value(r'Context.navbar', self.navbar)

    def __read_misc_options(self, config):
        # <meta> tags
        self.meta_tags = {}
        for k, v in extract_kvps(config, 'meta_tags', allow_blank_values=True).items():
            self.meta_tags[k] = v
        self.verbose_value(r'Context.meta_tags', self.meta_tags)

        self.html_header = self.__option(config, r'html_header', r'')  # HTML_HEADER in m.css
        self.robots = self.__option(config, r'robots', True)  # <meta>

        # site_url: the absolute base every feed, sitemap and canonical link needs. deliberately not
        # guessed from 'github': that is wrong for <user>.github.io repos and every custom domain, and a
        # wrong base baked into a published feed is worse than no feed at all
        self.site_url = ''
        if config.get(r'site_url'):
            url = config[r'site_url'].rstrip(r'/')
            if not re.fullmatch(r'https?://[^\s/]+(?:/[^\s]*)?', url):
                raise Error(rf'site_url: expected an absolute http(s) URL, got {config["site_url"]!r}')
            self.site_url = url
        self.verbose_value(r'Context.site_url', self.site_url)

        self.sitemap = config.get(r'sitemap', bool(self.site_url))
        if self.sitemap and not self.site_url:
            self.warning(r'sitemap: requires site_url to be set; no sitemap will be generated', fatal=False)
            self.sitemap = False
        self.verbose_value(r'Context.sitemap', self.sitemap)

        # inline namespaces for old versions of doxygen
        self.inline_namespaces = {*Defaults.inline_namespaces, *read_strings(config, r'inline_namespaces')}
        self.verbose_value(r'Context.inline_namespaces', self.inline_namespaces)

        self.excluded_symbols = set(read_strings(config, r'excluded_symbols'))

        # implementation headers
        self.implementation_headers = []
        for header in config.get(r'implementation_headers', {}):
            impls = [i.replace('\\', '/') for i in read_strings(config[r'implementation_headers'], header)]
            impls = sorted(set(impls))
            header = header.strip().replace('\\', '/')
            if header.find(r'*') != -1:
                raise Error(rf"implementation_headers: target header path '{header}' may not have wildcards")
            if header and impls:
                self.implementation_headers.append([header, impls])
        self.implementation_headers = tuple(self.implementation_headers)
        self.verbose_value(r'Context.implementation_headers', self.implementation_headers)

        self.show_includes = self.__option(config, r'show_includes', True)  # SHOW_INCLUDES
        self.internal_docs = self.__option(config, r'internal_docs', False)  # INTERNAL_DOCS
        self.lightbox = self.__option(config, r'lightbox', True)
        self.generate_tagfile = self.__option(config, r'generate_tagfile', True)  # GENERATE_TAGFILE

        # the characters that are not allowed in a windows file name, and whitespace
        tagfile_name = re.sub(r'[\\/:*?"<>|\s\x00-\x1f]', r'_', self.name)
        self.tagfile_path = Path(self.temp_dir, rf'{tagfile_name}.tagfile.xml' if tagfile_name else r'tagfile.xml')

    @property
    def has_feed(self) -> bool:
        return bool(
            self.site_url
            and self.blog.feed
            and not self.no_site_artefacts
            and any(not post[r'draft'] for post in self.blog_posts)
        )

    def __enter__(self):
        return self

    def __exit__(self, type, value, traceback):
        if self.cleanup:
            delete_directory(self.temp_dir, logger=self.verbose_logger)

    def __bool__(self):
        return True


__all__ = ['Context', 'cached_tagfile_path']
