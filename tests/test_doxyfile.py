#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the preparation of the doxygen input (poxy.pipeline.doxyfile, poxy.doxygen). Nothing here runs doxygen.
"""

import os
from pathlib import Path

import pytest
from utils import make_context

from poxy import doxygen
from poxy.pipeline.doxyfile import find_ambiguous_markdown_stems, preprocess_temp_pages
from poxy.utils import Error


@pytest.mark.parametrize(
    'value,expected',
    [
        (None, ''),
        (True, 'YES'),
        (16, '16'),
        ('a b', '"a b"'),
        ('X="a"', r'"X=\"a\""'),
        ('a\nb\r\nc\n', '"a b c"'),
        (Path('a b'), '"a b"'),
    ],
)
def test_format_for_doxyfile(value, expected):
    assert doxygen.format_for_doxyfile('KEY', value) == expected


@pytest.mark.parametrize('value', ['a\\', 'a\\\n'])
def test_a_value_that_ends_with_a_backslash_is_an_error(value):
    with pytest.raises(Error, match='^ALIASES: '):
        doxygen.format_for_doxyfile('ALIASES', value)


@pytest.mark.skipif(os.name == 'nt', reason='needs an executable script')
def test_the_doxygen_path_keeps_the_name_of_a_symlink(tmp_path, monkeypatch):
    program = tmp_path / 'launcher'
    program.write_text('#!/bin/sh\n', encoding='utf-8')
    program.chmod(0o755)
    (tmp_path / 'doxygen').symlink_to(program)
    monkeypatch.setenv('PATH', str(tmp_path))
    monkeypatch.delattr(doxygen.path, 'val', raising=False)
    try:
        assert doxygen.path() == tmp_path / 'doxygen'
    finally:
        doxygen.path.__dict__.pop('val', None)


@pytest.mark.parametrize(
    'files,config,expected',
    [
        (('a/README.md', 'b/README.md'), '', ['readme']),
        (('a/readme.markdown', 'b/README.md'), '', ['readme']),
        (('a/README.md', 'b/guide.md'), '', []),
        (('README.md', 'a/README.md'), 'main_page = true', []),
        (('README.md', 'a/README.md', 'b/README.md'), 'main_page = true', ['readme']),
        (('a/AGENTS.md', 'b/AGENTS.md'), '', []),
        (('a/readme.h', 'b/README.md'), '', []),
    ],
)
def test_find_ambiguous_markdown_stems(tmp_path, files, config, expected):
    for file in files:
        (tmp_path / file).parent.mkdir(exist_ok=True)
        (tmp_path / file).write_text('# T\n', encoding='utf-8')
    context = make_context(tmp_path, f"{config}\n[sources]\nrecursive_paths = ['.']\n")
    assert find_ambiguous_markdown_stems(context) == expected


def process_page(tmp_path, option: str, content: bytes) -> str:
    (tmp_path / 'page.md').write_bytes(content)
    context = make_context(tmp_path, f"{option} = 'page.md'\n")
    preprocess_temp_pages(context)
    return getattr(context, option).read_text(encoding='utf-8')


@pytest.mark.parametrize(
    'text,expected',
    [
        ('a\n<br><br>\n## B', 'a\n## B'),
        ('a\n\n<br /><br />\n\n## B', 'a\n\n## B'),
        ('```\n<br><br>\n```', '```\n<br><br>\n```'),
    ],
)
def test_double_line_breaks_are_removed_from_the_main_page(tmp_path, text, expected):
    assert process_page(tmp_path, 'main_page', text.encode('utf-8')) == expected


def test_a_byte_order_mark_does_not_hide_the_title_of_the_changelog(tmp_path):
    text = process_page(tmp_path, 'changelog', b'\xef\xbb\xbf# Changelog\r\n\r\n## v1\r\n')
    assert text == '/// @page poxy_changelog Changelog\n/// @tableofcontents\n///\n/// # v1 {#poxy_changelog_v1}\n'


def test_a_changelog_that_is_not_utf8_is_still_a_page(tmp_path):
    assert 'caf\N{REPLACEMENT CHARACTER}' in process_page(tmp_path, 'changelog', b'# Changelog\n\ncaf\xe9\n')


def test_commands_in_the_changelog_are_text(tmp_path):
    text = process_page(tmp_path, 'changelog', b'# Changelog\n\n## fixed @ref\n')
    assert '@ref' not in text
    assert '{#poxy_changelog_fixed_ref}' in text
