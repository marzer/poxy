#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the standalone markdown input filter (poxy.mdfilter), wired into Doxygen via FILTER_PATTERNS.
"""

import html
import os
import re
import subprocess
import sys

import pytest

from poxy import mdfilter
from poxy.defaults import Defaults
from poxy.mdfilter import (
    SENTINEL_AMP,
    SENTINEL_AT,
    SENTINEL_HEX,
    SENTINEL_LINK,
    label_headings,
    normalize_toc_directives,
    preprocess,
    promote_headings,
    protect_entities,
    protect_links,
    restore_entities,
    setext_to_atx,
    slugify,
    split_heading_label,
    strip_handrolled_toc,
)


def test_toc_html_level_retargeted_to_xml():
    # doxygen omits <tableofcontents> from XML for the HTML-only form; retarget to XML so it emits it (pruned)
    assert (
        normalize_toc_directives('# T\n\n@tableofcontents{HTML:2}\n\n## A\n')
        == '# T\n\n@tableofcontents{XML:2}\n\n## A\n'
    )


def test_toc_backslash_html_level_retargeted():
    assert normalize_toc_directives('\\tableofcontents{HTML:1}\n') == '@tableofcontents{XML:1}\n'


def test_toc_markdown_marker_retargeted():
    assert normalize_toc_directives('# T\n\n[TOC]\n\n## A\n') == '# T\n\n@tableofcontents\n\n## A\n'


def test_plain_tableofcontents_unchanged():
    text = '# T\n\n@tableofcontents\n\n## A\n'
    assert normalize_toc_directives(text) == text


def test_toc_marker_in_prose_not_touched():
    # only a standalone [TOC] line is a directive; a bracketed link/text elsewhere must survive
    text = 'see the [TOC] section for details\n'
    assert normalize_toc_directives(text) == text


def test_strips_handrolled_toc_and_inserts_directive():
    text = "# Title\n\nIntro.\n\n- [A](#a)\n- [B](#b)\n  - [B1](#b1)\n\n## A\n"
    out = strip_handrolled_toc(text)
    assert '[A](#a)' not in out
    assert '[B1](#b1)' not in out
    assert '@tableofcontents' in out  # inserted where the list was, since none existed
    assert '## A' in out  # real content untouched


def test_strips_handrolled_toc_without_duplicating_existing_directive():
    text = "# Title\n\n@tableofcontents\n\n- [A](#a)\n- [B](#b)\n\n## A\n"
    out = strip_handrolled_toc(text)
    assert '[A](#a)' not in out
    assert out.count('@tableofcontents') == 1  # not duplicated


def test_respects_existing_toc_marker_variants():
    for marker in ('[TOC]', '\\tableofcontents'):
        text = f"# T\n\n{marker}\n\n- [A](#a)\n- [B](#b)\n\n## A\n"
        out = strip_handrolled_toc(text)
        assert '[A](#a)' not in out
        assert '@tableofcontents' not in out  # the existing marker already provides the TOC


def test_leaves_ordinary_link_lists_alone():
    # a list of EXTERNAL links is not a TOC and must survive
    text = "# T\n\n- [Home](https://example.com)\n- [Docs](https://example.com/docs)\n\n## Section\n"
    assert strip_handrolled_toc(text) == text


def test_leaves_mixed_content_lists_alone():
    # items that are not purely a single in-page anchor link are not a TOC
    text = "# T\n\n- [A](#a) and some prose\n- plain bullet\n\n## A\n"
    assert strip_handrolled_toc(text) == text


def test_ignores_single_item_list():
    # a lone anchor-link bullet is not enough to be considered a TOC
    text = "# T\n\n- [A](#a)\n\n## A\n"
    assert strip_handrolled_toc(text) == text


def test_noop_when_no_list():
    text = "# T\n\nJust prose.\n\n## A\n\ntext\n"
    assert strip_handrolled_toc(text) == text


def test_a_handrolled_toc_in_a_code_fence_is_not_a_toc():
    text = '# T\n\n```md\n- [A](#a)\n- [B](#b)\n```\n'
    assert strip_handrolled_toc(text) == text


def test_a_toc_directive_in_a_code_fence_does_not_count_as_the_toc():
    text = '# T\n\n- [A](#a)\n- [B](#b)\n\n```\n@tableofcontents\n```\n'
    assert strip_handrolled_toc(text) == '# T\n\n@tableofcontents\n\n```\n@tableofcontents\n```\n'


def test_stripping_a_handrolled_toc_does_not_collapse_blank_lines_in_code():
    code = '```\na\n\n\n\nb\n```\n'
    assert strip_handrolled_toc(f'# T\n\n- [A](#a)\n- [B](#b)\n\n{code}').endswith(code)


@pytest.mark.parametrize('directive', ['[TOC]', '@tableofcontents{HTML:2}'])
def test_toc_directives_in_a_code_fence_are_not_retargeted(directive):
    text = f'# T\n\n```md\n{directive}\n```\n'
    assert normalize_toc_directives(text) == text


# ----------------------------------------------------------------------------------------------------------------------
# protect_entities (hide &amp; / &#x..; behind underscore-free sentinels so doxygen doesn't mangle them)
# ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('entity', ['&amp;', '&#x2764;', '&#x9;', '&#x1F600;', '&#8212;', '&#128512;'])
def test_protect_entities_hides_and_restores_an_entity(entity):
    text = f'a {entity} b'
    assert '&' not in protect_entities(text)
    assert restore_entities(protect_entities(text)) == html.unescape(text)


@pytest.mark.parametrize('text', ['Caf&#xE9;e', 'gr&#xFC;&#xDF;en', 'a&#8212;2', 'x&#xE9;z'])
def test_a_restored_entity_does_not_absorb_the_text_after_it(text):
    assert restore_entities(protect_entities(text)) == html.unescape(text)


@pytest.mark.parametrize('code', ['`&amp; &#8212;`', '``a ` &lt;``', '`a && b`'])
def test_an_entity_in_a_code_span_is_literal_text(code):
    assert not re.search(r'&#?\w+;', protect_entities(code))
    assert restore_entities(protect_entities(code)) == code


@pytest.mark.parametrize('code', ['```html\n&amp; &#xA9;\n```', '@code{.html}\n&amp;\n@endcode'])
def test_protect_entities_ignores_code_blocks(code):
    text = f'before\n\n{code}\n\nafter'
    assert protect_entities(text) == text


def test_protect_entities_still_applies_between_code_spans():
    assert protect_entities('`a` &amp; `b`') == f'`a` {SENTINEL_AMP} `b`'


def test_sentinels_are_underscore_free_so_mcss_add_wbr_leaves_them_intact():
    # m.css's add_wbr() injects <wbr/> at '_', '::' and '/'; the sentinels must contain none of those
    for s in (SENTINEL_AMP, SENTINEL_AT, SENTINEL_HEX, SENTINEL_LINK):
        assert '_' not in s and '::' not in s and '/' not in s


def test_protect_entities_leaves_bare_text_alone():
    text = 'no entities here, just prose & a bare ampersand'
    assert protect_entities(text) == text


def test_restore_entities_reverses_all_sentinels():
    # &amp; and &#x..; come from protect_entities; the @ sentinel is injected by the changelog path
    protected = protect_entities('a &amp; b, heart &#x2764;') + f' at {SENTINEL_AT} here'
    assert restore_entities(protected) == 'a & b, heart \N{HEAVY BLACK HEART} at @ here'


@pytest.mark.parametrize(
    'before,after',
    [
        ('[x](', '/a)'),
        ('[x](', '/a "title")'),
        ('[x]( ', '/a )'),
        ('[x](<', '/a b>)'),
        ('[x](', '/)'),
        ('[x](', '//example.com/a)'),
        ('[x](', '.clang-format)'),
        ('[a [b] c](', '/a)'),
        ('[![alt](/b.png)](', '/b.png)'),
        ('text [x][ref]\n\n[ref]: ', '/a "title"'),
    ],
)
def test_protect_links(before, after):
    protected = f'{before}{SENTINEL_LINK}{after}'
    assert protect_links(before + after) == protected
    assert protect_links(protected) == protected
    assert restore_entities(protected) == before + after


@pytest.mark.parametrize(
    'text',
    [
        '[x](a/b)',
        '[x](./a)',
        '[x](#a)',
        '[x](https://example.com/a)',
        '[x](/a.md)',
        '![x](/a.png)',
        '![a [b] c](/a.png)',
        '[ref]: /a.png',
        r'\[x\](/a)',
        '`[x](/a)`',
        '```\n[x](/a)\n```',
    ],
)
def test_protect_links_ignores(text):
    assert protect_links(text) == text


def test_slugify_reduces_markup_to_bare_anchor():
    assert slugify('Hello, World!') == 'hello_world'
    assert slugify('`code` and **bold**') == 'code_and_bold'
    assert slugify('A [link](https://example.com) here') == 'a_link_here'
    assert slugify('Already {#labelled}') == 'already'


def test_slugify_returns_blank_when_nothing_survives():
    assert slugify('!!!') == ''
    assert slugify('日本語') == ''


def test_setext_headings_become_atx():
    assert setext_to_atx('Title\n=====\n\nBody\n') == '# Title\n\nBody\n'
    assert setext_to_atx('Sub\n---\n') == '## Sub\n'


def test_setext_conversion_ignores_table_separators_and_fenced_code():
    table = '| a | b |\n|---|---|\n| 1 | 2 |\n'
    assert setext_to_atx(table) == table
    fenced = '```\nnot a heading\n=====\n```\n'
    assert setext_to_atx(fenced) == fenced


def test_promote_headings_shifts_every_level_up_by_one():
    assert promote_headings('## A\n### B\n###### F\n') == '# A\n## B\n##### F\n'


def test_promote_headings_leaves_h1_and_fenced_hashes_alone():
    assert promote_headings('# A\n') == '# A\n'
    fenced = '```cpp\n#define FOO 1\n## not a heading\n```\n'
    assert promote_headings(fenced) == fenced


def test_label_headings_derives_slugs_from_text():
    assert label_headings('# Hello World\n') == '# Hello World {#hello_world}\n'


def test_label_headings_dedupes_repeated_titles():
    out = label_headings('# Notes\n\n# Notes\n\n# Notes\n')
    assert out == '# Notes {#notes}\n\n# Notes {#notes_2}\n\n# Notes {#notes_3}\n'


def test_label_headings_is_idempotent_and_respects_explicit_labels():
    once = label_headings('# A {#custom}\n\n# B\n')
    assert once == '# A {#custom}\n\n# B {#b}\n'
    assert label_headings(once) == once


def test_label_headings_avoids_colliding_with_an_explicit_label_declared_later():
    # the explicit '{#a}' below must win, so the derived slug for the first heading has to dodge it
    out = label_headings('# A\n\n# Something {#a}\n')
    assert out == '# A {#a_2}\n\n# Something {#a}\n'


def test_label_headings_falls_back_when_the_title_slugifies_to_nothing():
    assert label_headings('# 日本語\n') == '# 日本語 {#section}\n'


def test_label_headings_namespaces_slugs_by_prefix():
    # doxygen section labels share one global namespace, so two pages both headed 'Overview' would
    # collide: it warns, then m.css dies on an id-prefix assertion and the build fails
    assert label_headings('# Overview\n', 'page_a') == '# Overview {#page_a_overview}\n'
    assert label_headings('# Overview\n', 'page_b') == '# Overview {#page_b_overview}\n'


def test_label_headings_dedupe_still_applies_within_a_prefix():
    out = label_headings('# A\n\n# A\n', 'p')
    assert out == '# A {#p_a}\n\n# A {#p_a_2}\n'


def test_preprocess_keeps_explicit_subheading_labels_verbatim():
    out = preprocess('# Overview\n\n## Details {#the_details}\n\n## More\n', 'notes')
    assert '## Details {#the_details}' in out
    assert '## More {#notes_more}' in out


def test_split_heading_label():
    assert split_heading_label('Details {#the_details}') == ('Details', 'the_details')
    assert split_heading_label('## Details {#the_details}  ') == ('## Details', 'the_details')
    assert split_heading_label('Details') == ('Details', '')
    # a label needs no whitespace in it, so this is prose rather than an anchor
    assert split_heading_label('Details {# not a label}') == ('Details {# not a label}', '')


def test_preprocess_prefixes_from_the_caller():
    assert '{#notes_details}' in preprocess('# Overview\n\n## Details\n', 'notes')


def test_preprocess_leaves_the_page_title_heading_unlabelled():
    # doxygen takes that heading's label as the page id, so labelling it renames the output file
    out = preprocess('# Overview\n\n## Details\n', 'notes')
    assert out.splitlines()[0] == '# Overview'


def test_label_headings_skips_fenced_code():
    fenced = '```\n# not a heading\n```\n'
    assert label_headings(fenced) == fenced


@pytest.mark.parametrize(
    'begin,end',
    [
        ('@code{.py}', '@endcode'),
        ('\\code', '\\endcode'),
        ('@verbatim', '@endverbatim'),
        ('@python', '@endpython'),
        ('@bash', '@ebash'),
        ('@cmake', '@endcode'),
    ],
)
def test_headings_skip_doxygen_code_commands(begin, end):
    text = f'{begin}\n# a comment\n---\n{end}\n'
    assert label_headings(setext_to_atx(text)) == text
    assert label_headings(f'{text}\n# A\n') == f'{text}\n# A {{#a}}\n'


@pytest.mark.parametrize('line', ['@code x @endcode', '@bash with no closing command', '@codeinclude x'])
def test_a_line_that_opens_no_code_block_does_not_hide_the_headings_after_it(line):
    assert label_headings(f'{line}\n\n# A\n') == f'{line}\n\n# A {{#a}}\n'


def test_every_builtin_code_alias_is_known_to_the_filter():
    # mdfilter.py is not allowed to import poxy.defaults
    for name, value in Defaults.aliases.items():
        if value.startswith('@code'):
            assert mdfilter.fence_mask([f'@{name}', '# x', f'@end{name}']) == [True, True, True], name
        elif value == '@endcode':
            assert mdfilter.fence_mask(['@code', f'@{name}', 'x']) == [True, True, False], name


def test_preprocess_labels_headings_before_entities_are_hidden():
    # slugs must come from the real heading text, not from a sentinel
    out = preprocess('# Title\n\n## A &amp; B\n')
    assert '{#a_amp_b}' in out
    assert SENTINEL_AMP not in out[out.index('{#') :]


def test_filter_output_is_utf8_in_any_locale(tmp_path):
    source = tmp_path / 'x.md'
    source.write_text('# T\n\na \N{RIGHTWARDS ARROW} b\n', encoding='utf-8')
    result = subprocess.run(
        [sys.executable, mdfilter.__file__, str(source)],
        env={**os.environ, 'PYTHONIOENCODING': 'cp1252', 'PYTHONUTF8': '0'},
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert re.search('a \N{RIGHTWARDS ARROW} b', result.stdout.decode('utf-8'))
