#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Checks that the documentation matches the config schema, the defaults and the command line.
"""

import re
import sys
from operator import attrgetter

import pytest
from utils import REPO_ROOT, make_context

from poxy.defaults import Defaults
from poxy.main import main
from poxy.project import Context
from poxy.utils import is_uri

DEPRECATED_OPTIONS = {'defines', 'code_blocks.string_literals', 'code_blocks.numeric_literals'}

DOCS = REPO_ROOT / 'docs'
CONFIGURATION = (DOCS / 'configuration.md').read_text(encoding='utf-8')
_SPLIT = re.split(r'^## `([^`]+)`\n', CONFIGURATION, flags=re.M)
SECTIONS = dict(zip(_SPLIT[1::2], _SPLIT[2::2]))
MARKDOWN_FILES = [REPO_ROOT / 'README.md', REPO_ROOT / 'CONTRIBUTING.md', *sorted(DOCS.glob('*.md'))]


def schema_options(schema: dict, prefix=''):
    for key, value in schema.items():
        key = getattr(key, 'schema', key)
        if not isinstance(key, str):  # the entries of a table with keys that the user chooses
            continue
        yield prefix + key
        if isinstance(value, dict):
            yield from schema_options(value, f'{prefix}{key}.')


def test_every_config_option_has_a_section():
    schema = Context._Context__config_schema.schema  # pyright: ignore[reportAttributeAccessIssue]
    options = set(schema_options(schema))
    assert options - DEPRECATED_OPTIONS == set(SECTIONS)


def test_boolean_defaults(tmp_path):
    ctx = make_context(tmp_path)
    documented = {}
    for option, section in SECTIONS.items():
        default = re.search(r'^#### Default:\n\n`(true|false)`$', section, flags=re.M)
        if default:
            documented[option] = default[1] == 'true'
    del documented['jquery']  # the context has no attribute for it
    assert documented
    assert {option: bool(attrgetter(option)(ctx)) for option in documented} == documented


def test_navbar_values():
    section = SECTIONS['navbar']
    for value in Defaults.navbar_all:
        assert f'| `{value}` ' in section
    default = re.search(r'^#### Default:\n\n(.+)$', section, flags=re.M)
    assert default is not None
    assert re.findall(r'`([^`]+)`', default[1]) == [*Defaults.navbar, 'repo', 'theme']


def test_default_source_patterns():
    default = re.search(r'^-   `patterns`: (.+)$', SECTIONS['sources.patterns'], flags=re.M)
    assert default is not None
    assert set(re.findall(r'`([^`]+)`', default[1])) == set(Defaults.source_patterns)


def test_builtin_macros():
    for macro in Defaults.macros:
        assert f'| `{macro}` ' in SECTIONS['macros']


def test_builtin_aliases():
    text = (DOCS / 'aliases.md').read_text(encoding='utf-8')
    documented = set(re.findall(r'@\w+', text))
    assert {'@' + alias.partition('{')[0] for alias in Defaults.aliases} <= documented


def test_command_line_options(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['poxy', '--help'])
    with pytest.raises(SystemExit):
        main(invoker=False)
    readme = (REPO_ROOT / 'README.md').read_text(encoding='utf-8')
    usage = readme[readme.index('usage: poxy ') : readme.index('usage: poxyblog ')]
    options = re.compile(r'^  (?:-\w, )?(--[\w-]+)', flags=re.M)
    assert options.findall(usage) == options.findall(capsys.readouterr().out)


def anchors(markdown: str) -> set:
    headings = re.findall(r'^#+ (.+)$', markdown, flags=re.M)
    return {re.sub(r'[^\w\- ]', '', heading.lower()).strip().replace(' ', '-') for heading in headings}


@pytest.mark.parametrize('file', MARKDOWN_FILES, ids=lambda file: file.name)
def test_links(file):
    text = re.sub(r'^```.*?^```', '', file.read_text(encoding='utf-8'), flags=re.M | re.S)
    definitions = re.findall(r'^\[([^\]]+)\]: (\S+)$', text, flags=re.M)

    # markdown ignores the case of a label, and uses the first definition
    labels = [label.lower() for label, _ in definitions]
    assert sorted(labels) == sorted(set(labels))

    inline = re.findall(r'\]\(([^)\s]+)\)', re.sub(r'`[^`]*`', '', text))
    for target in [*inline, *(uri for _, uri in definitions)]:
        if is_uri(target):
            continue
        path, _, anchor = target.partition('#')
        linked = file.parent / path if path else file
        assert linked.exists(), target
        if anchor:
            assert anchor in anchors(linked.read_text(encoding='utf-8')), target
