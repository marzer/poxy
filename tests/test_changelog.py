#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the repository links added to the changelog page (poxy.pipeline.doxyfile.preprocess_temp_pages).
"""

import pytest
from utils import doxygen_available, make_context

from poxy.mdfilter import SENTINEL_AT
from poxy.pipeline.doxyfile import preprocess_temp_pages

pytestmark = pytest.mark.skipif(not doxygen_available(), reason='doxygen not found on PATH')


def process_changelog(tmp_path, text: str) -> str:
    """the changelog page for some markdown, without the leading '/// ' of each line"""
    (tmp_path / 'CHANGELOG.md').write_text(f'# Changelog\n\n{text}\n', encoding='utf-8')
    ctx = make_context(tmp_path, "changelog = 'CHANGELOG.md'\ngithub = 'a/b'\n")
    preprocess_temp_pages(ctx)
    assert ctx.changelog is not None
    lines = ctx.changelog.read_text(encoding='utf-8').splitlines()
    body = '\n'.join(line[4:] for line in lines[lines.index('/// @tableofcontents') + 2 :])
    return body.replace(SENTINEL_AT, '@')


@pytest.mark.parametrize(
    'text,expected',
    [
        ('#12', '[#12](https://github.com/a/b/issues/12)'),
        ('(#12)', '([#12](https://github.com/a/b/issues/12))'),
        ('[#12]', '[[#12](https://github.com/a/b/issues/12)]'),
        ('fixed #12, #13.', None),
        # github's /pulls/12 is a list of pull requests
        ('!12', '[!12](https://github.com/a/b/pull/12)'),
        ('thanks @some-user!', 'thanks [@some-user](https://github.com/some-user)!'),
    ],
)
def test_references_become_links(tmp_path, text, expected):
    if expected is None:
        expected = 'fixed [#12](https://github.com/a/b/issues/12), [#13](https://github.com/a/b/issues/13).'
    assert process_changelog(tmp_path, text) == expected


@pytest.mark.parametrize(
    'text',
    [
        'mail me@example.com',
        'the colours #0f0f0f, #12ab34 and #000000',
        'other/repo#12',
        'v1.2.3#4',
        '`#12`, `@user` and `` `!12 ``',
        '```\n#12 @user !12\n```',
        '[#12](https://example.com/12)',
        '[see #12 by @user](https://example.com/12)',
        '![#12](https://example.com/12.png)',
        '[#12][x]\n\n[x]: https://example.com/#12',
        '[#12]\n\n[#12]: https://example.com/12',
        'https://example.com/#12 and <https://example.com/@user>',
        '<a href="#12">x</a>',
        '\\#12',
    ],
)
def test_other_text_is_not_linked(tmp_path, text):
    assert process_changelog(tmp_path, text) == text


def test_an_explicit_heading_label_is_not_linked(tmp_path):
    assert process_changelog(tmp_path, '## v1 {#1-0-0}\n\ntext') == '# v1 {#1-0-0}\n\ntext'


def test_a_numeric_entity_is_not_an_issue_number(tmp_path):
    assert 'github.com' not in process_changelog(tmp_path, 'it&#39;s')
