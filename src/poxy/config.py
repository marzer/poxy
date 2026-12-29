#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Structured config components parsed from poxy.toml (warnings, code blocks, input path sets) plus the
small config-parsing helpers used by project.Context.
"""

import copy

from .defaults import Defaults
from .schemas import *
from .utils import *

CONFIG_CANDIDATES = (r'poxy.toml', r'docs/poxy.toml', r'doc/poxy.toml', r'doxygen/poxy.toml')
"""Where a config is searched for in a directory."""


def find_config(path) -> Path:
    """Returns the absolute path of a config file, given that file or a directory that contains it."""
    path = coerce_path(path).resolve()
    if path.is_file():
        return path
    if not path.is_dir():
        raise Error(rf"config '{path}' did not exist")
    for candidate in CONFIG_CANDIDATES:
        if (path / candidate).is_file():
            return path / candidate
    raise Error(rf"no poxy.toml found in '{path}'")


def extract_kvps(config: dict, table: str) -> dict[str, str]:
    """Returns a table as strings, without leading and trailing whitespace."""
    out = {}
    for key, value in config.get(table, {}).items():
        key = key.strip()
        if not key:
            raise Error(rf'{table}: keys cannot be blank')
        if key in out:
            raise Error(rf'{table}.{key}: cannot be specified more than once')
        out[key] = str(value).lower() if isinstance(value, bool) else str(value).strip()
    return out


def read_strings(config: dict, option: str) -> list[str]:
    """Returns the non-blank strings of an option that is a string or an array of strings, without leading and
    trailing whitespace."""
    values = (str(v).strip() for v in coerce_collection(config.get(option, [])))
    return [v for v in values if v]


def assert_no_unexpected_keys(raw, validated, prefix=''):
    for key in raw:
        if key not in validated:
            raise Error(rf"Unknown config property '{prefix}{key}'")
        if isinstance(validated[key], dict):
            assert_no_unexpected_keys(raw[key], validated[key], prefix=rf'{prefix}{key}.')
    return validated


class Warnings:
    schema = {Optional(r'enabled'): bool, Optional(r'treat_as_errors'): bool, Optional(r'undocumented'): bool}

    def __init__(self, config):
        self.enabled = True
        self.treat_as_errors = False
        self.undocumented = False
        for option, value in (config or {}).get(r'warnings', {}).items():
            setattr(self, option, value)


class Blog:
    schema = {
        Optional(r'enabled'): bool,
        Optional(r'dir'): Stripped(str, allow_empty=False),
        Optional(r'title'): Stripped(str, allow_empty=False),
        Optional(r'id'): And(
            Stripped(str, allow_empty=False),  # pyright: ignore[reportArgumentType]
            re.compile(r'[a-zA-Z0-9_.-]+').fullmatch,
            error=r"expected letters, digits, '_', '-' and '.' only",
        ),
        Optional(r'navbar'): bool,
        Optional(r'drafts'): bool,
        Optional(r'tags'): bool,
        Optional(r'feed'): bool,
        Optional(r'feed_limit'): int,
    }

    def __init__(self, config):
        self.enabled = True
        self.dir = r'blog'
        self.title = r'Blog'
        self.id = r'blog'
        self.navbar = True
        self.drafts = False
        self.tags = True
        self.feed = True
        self.feed_limit = 20
        # poxyblog does not validate the config
        for option, value in (config or {}).get(r'blog', {}).items():
            setattr(self, option, value.strip() if isinstance(value, str) else value)
        self.feed_limit = max(1, self.feed_limit)


class PostBuild:
    # each [[post]] entry is a group of commands sharing options; a command is a string or an argv array
    _command = Or(
        Stripped(str, allow_empty=False),  # pyright: ignore[reportArgumentType]
        [Stripped(str, allow_empty=False)],  # pyright: ignore[reportArgumentType]
    )
    # strict Schema so unknown per-entry keys are rejected (the outer schema ignores extras, and
    # assert_no_unexpected_keys doesn't recurse into list elements)
    _entry = Schema(
        {
            r'commands': [_command],
            Optional(r'shell'): bool,
            Optional(r'working_directory'): OneOf(r'output', r'config'),
            Optional(r'allow_failure'): bool,
            Optional(r'timeout'): OneOf(int, float),
        }
    )
    schema = [_entry]

    def __init__(self, config):
        # one dict for each command; either raw or argv is set
        self.commands = []
        for entry in (config or {}).get(r'post', []):
            for command in filter(None, entry[r'commands']):
                is_argv = isinstance(command, list)
                self.commands.append(
                    dict(
                        raw=None if is_argv else command,
                        argv=command if is_argv else None,
                        shell=entry.get(r'shell', False),
                        working_directory=entry.get(r'working_directory', r'output'),
                        allow_failure=entry.get(r'allow_failure', False),
                        timeout=entry.get(r'timeout'),
                    )
                )


class CodeBlocks:
    schema = {
        Optional(r'types'): ValueOrArray(str),
        Optional(r'macros'): ValueOrArray(str),
        Optional(r'string_literals'): ValueOrArray(str),  # deprecated
        Optional(r'numeric_literals'): ValueOrArray(str),  # deprecated
        Optional(r'enums'): ValueOrArray(str),
        Optional(r'namespaces'): ValueOrArray(str),
        Optional(r'functions'): ValueOrArray(str),
    }

    def __init__(self, config, macros):
        self.types = copy.deepcopy(Defaults.cb_types)
        self.macros = copy.deepcopy(Defaults.cb_macros)
        self.enums = copy.deepcopy(Defaults.cb_enums)
        self.namespaces = copy.deepcopy(Defaults.cb_namespaces)
        self.functions = copy.deepcopy(Defaults.cb_functions)

        for option in (r'types', r'macros', r'enums', r'namespaces', r'functions'):
            for pattern in read_strings(config.get(r'code_blocks', {}), option):
                compile_user_regex(rf'code_blocks.{option}', pattern, embedded=True)
                getattr(self, option).add(pattern)

        names = (macro.partition(r'(')[0].strip() for macro in macros)
        self.macros.update(name for name in names if name)


class Inputs:
    schema = {
        Optional(r'paths'): ValueOrArray(str),
        Optional(r'recursive_paths'): ValueOrArray(str),
        Optional(r'ignore'): ValueOrArray(str),
    }

    def __init__(self, config, key, input_dir, additional_inputs=(), additional_recursive_inputs=()):
        config = config.get(key, {})

        def with_subdirectories(path: Path) -> list[Path]:
            if not path.is_dir():
                return [path]
            return [path, *enumerate_directories(path, filter=lambda p: not p.name.startswith(r'.'), recursive=True)]

        def relative(path: Path) -> str:
            # windows has no relative path from one drive to another
            is_same_drive = path.drive == Path(input_dir).drive
            return Path(os.path.relpath(path, input_dir) if is_same_drive else path).as_posix()

        paths = set()
        self.roots = set()  # the directories from the config, without their subdirectories
        for option in (r'paths', r'recursive_paths'):
            for value in read_strings(config, option):
                path = Path(input_dir, value.replace('\\', '/')).resolve()
                if not (path.is_file() or path.is_dir()):
                    raise Error(rf"{key}.{option}: '{path}' did not exist or was not a file or directory")
                self.roots.add(path if path.is_dir() else path.parent)
                paths.update(with_subdirectories(path) if option == r'recursive_paths' else [path])

        for pattern in read_strings(config, r'ignore'):
            regex = compile_user_regex(rf'{key}.ignore', pattern)
            paths = {p for p in paths if not regex.search(relative(p))}

        for path in filter(None, additional_recursive_inputs):
            paths.update(with_subdirectories(path.resolve()))

        # doxygen orders pages by input order, and the temp dir of the additional inputs can sort anywhere
        additional_paths = {path.resolve() for path in additional_inputs if path}
        self.paths = [*sorted(paths - additional_paths), *sorted(additional_paths)]


class FilteredInputs(Inputs):
    schema = combine_dicts(Inputs.schema, {Optional(r'patterns'): ValueOrArray(str)})

    def __init__(self, config, key, input_dir, additional_inputs=(), additional_recursive_inputs=()):
        super().__init__(config, key, input_dir, additional_inputs, additional_recursive_inputs)
        config = config.get(key, {})
        self.patterns = set(read_strings(config, r'patterns')) if r'patterns' in config else None


class Sources(FilteredInputs):
    schema = combine_dicts(
        FilteredInputs.schema,
        {
            Optional(r'strip_paths'): ValueOrArray(str),
            Optional(r'strip_includes'): ValueOrArray(str),
            Optional(r'extract_all'): bool,
        },
    )

    def __init__(self, config, key, input_dir, additional_inputs=(), additional_strip_paths=()):
        super().__init__(config, key, input_dir, additional_inputs)
        config = config.get(key, {})

        if self.patterns is None:
            self.patterns = copy.deepcopy(Defaults.source_patterns)

        self.strip_paths = [*read_strings(config, r'strip_paths'), *(str(path) for path in additional_strip_paths)]
        self.strip_includes = [path.replace('\\', '/') for path in read_strings(config, r'strip_includes')]
        self.strip_includes.sort(key=lambda v: len(v), reverse=True)
        # the default is not in strip_paths, because that would change the ids of markdown pages
        roots = [] if r'strip_paths' in config else sorted(self.roots, key=lambda p: len(str(p)), reverse=True)
        self.include_roots = [rf'{root.as_posix()}/' for root in roots]
        self.extract_all = config.get(r'extract_all', False)
