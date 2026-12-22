#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the individual HTML and text fixers (poxy.fixers).
"""

import itertools
import re
import typing
from pathlib import Path
from types import SimpleNamespace

import pytest

from poxy import config, emoji, fixers, soup
from poxy.pipeline.xml import compile_regexes
from poxy.project import Context


def article(content: str) -> soup.HTMLDocument:
    return soup.HTMLDocument(
        f'<html><body><main><article><div><div><div>{content}</div></div></div></article></main></body></html>'
    )


def run_fixer(fixer, content: str, path='page.html', **context_attrs) -> str:
    doc = article(content)
    context = SimpleNamespace(emoji=emoji.Database(), **context_attrs)
    fixer(typing.cast(typing.Any, context), doc, Path(path))
    assert doc.article_content is not None
    return doc.article_content.decode_contents()


def run_text_fixer(fixer, text: str) -> str:
    out = fixer(typing.cast(typing.Any, None), text, Path('page.html'))
    return text if out is None else out


@pytest.mark.parametrize(
    'word', ['[link]', '[list]', '[limit]', '[line 3]', '[older]', '[ulong]', '[imgui]', '[entityless]', '[li/ol]']
)
def test_custom_tags_ignore_words_that_merely_start_with_a_tag_name(word):
    assert run_fixer(fixers.CustomTags(), f'<p>a {word} b</p>') == f'<p>a {word} b</p>'


def test_custom_tags_ignore_a_paired_opener_that_merely_starts_with_a_tag_name():
    assert run_fixer(fixers.CustomTags(), '<p>[begin] x [/b]</p>') == '<p>[begin] x [/b]</p>'


@pytest.mark.parametrize(
    'text,expected',
    [
        ('<p>a [b]c[/b] d</p>', '<p>a <b>c</b> d</p>'),
        ('<p>a [ span class="x" ]c[/span] d</p>', '<p>a <span class="x">c</span> d</p>'),
        ('<p>a [entity nbsp] d</p>', '<p>a \N{NO-BREAK SPACE} d</p>'),
        ('<p>a [set_class x] d</p>', '<p class="x">a  d</p>'),
        ('<p>[b]a [i]b[/i] c[/b]</p>', '<p><b>a <i>b</i> c</b></p>'),
        ('<p>[b]a[/b]</p><p>c</p><p>[i]d[/ i][u]e[/u]</p>', '<p><b>a</b></p><p>c</p><p><i>d</i><u>e</u></p>'),
        (
            '<ul><li>[b]a[/b]</li><li><em>[i]b[/i]</em></li></ul>',
            '<ul><li><b>a</b></li><li><em><i>b</i></em></li></ul>',
        ),
        ('<p>[b]a <em>b</em> c[/b]</p>', '<p><b>a <em>b</em> c</b></p>'),
        ('<p title="[b]a[/b]">c</p>', '<p title="&lt;b&gt;a&lt;/b&gt;">c</p>'),
        ('<div><p>[parent_set_class x]</p>[set_class y]</div>', '<div class="x"><p></p></div>'),
    ],
)
def test_custom_tags_are_substituted(text, expected):
    assert run_fixer(fixers.CustomTags(), text) == expected


@pytest.mark.parametrize('text', ['<pre>[b]a[/b] <span>[emoji tada]</span></pre>', '<code>[b]a[/b]</code>'])
def test_custom_tags_in_code_are_ignored(text):
    assert run_fixer(fixers.CustomTags(), text) == text


def test_every_parent_parent_tag_in_a_string_applies_to_the_same_element():
    out = run_fixer(
        fixers.CustomTags(),
        '<section><section><div><p>a [parent_parent_add_class one][parent_parent_add_class two] b</p></div></section></section>',
    )
    assert out == '<section><section><div class="one two"><p>a  b</p></div></section></section>'


@pytest.mark.parametrize(
    'key,codepoints', [('gb', '\U0001f1ec\U0001f1e7'), ('us', '\U0001f1fa\U0001f1f8'), ('de', '\U0001f1e9\U0001f1ea')]
)
def test_flag_emoji_keep_their_codepoint_order(key, codepoints):
    assert run_fixer(fixers.CustomTags(), f'<p>[emoji {key}]</p>') == f'<p>{codepoints}\ufe0f</p>'


def test_links_ignores_root_relative_links():
    link = '<a href="/other/index.html">x</a>'
    assert run_fixer(fixers.Links(), f'<p>{link}</p>') == f'<p>{link}</p>'


def test_links_replaces_a_link_to_a_missing_local_file(tmp_path):
    out = run_fixer(fixers.Links(), '<p><a href="missing.html">x</a></p>', tmp_path / 'page.html')
    assert out == '<p><span class="poxy-dead-link">x</span></p>'


@pytest.mark.parametrize('path,expected', [('foo/bar.h', 'bar.h'), ('other/bar.h', 'other/bar.h')])
def test_strip_includes_removes_a_path_prefix(path, expected):
    include = '<div class="m-doc-include"><a class="cpf" href="bar_8h.html">&lt;{}&gt;</a></div>'
    sources = SimpleNamespace(strip_includes=['foo/'])
    assert run_fixer(fixers.StripIncludes(), include.format(path), sources=sources) == include.format(expected)


@pytest.mark.parametrize(
    'rest,expected',
    [
        ('', ''),
        (' ', ''),
        ('<em>a <b>b</b></em>', '<p><em>a <b>b</b></em></p>'),
        ('<img src="x.png"/>', '<p><img src="x.png"/></p>'),
    ],
)
def test_code_blocks_are_moved_out_of_paragraphs(rest, expected):
    out = run_fixer(fixers.CodeBlocks(), f'<p><code class="m-code">x</code>{rest}</p>')
    assert out == f'<pre class="m-code">x</pre>{expected}'


@pytest.mark.parametrize(
    'code',
    [
        '<span class="mi">5</span><span class="o">*</span><span class="n">i</span>',
        '<span class="s">"a"</span><span class="o">+</span><span class="n">s</span>',
    ],
)
def test_pygments_does_not_join_an_identifier_to_the_literal_before_an_operator(code):
    code = f'<pre class="m-code">{code}</pre>'
    assert run_text_fixer(fixers.Pygments(), code) == code


@pytest.mark.parametrize('suffix', ['f', 'F', 'q', 'Q', 'ull', 'ms', '_km'])
def test_pygments_joins_a_literal_suffix_to_its_literal(suffix):
    code = f'<pre class="m-code"><span class="mf">1.0</span><span class="n">{suffix}</span></pre>'
    assert run_text_fixer(fixers.Pygments(), code) == f'<pre class="m-code"><span class="mf">1.0{suffix}</span></pre>'


def test_each_page_is_parsed_once():
    runs = [is_html for is_html, _ in itertools.groupby(fixers.create_all(), lambda f: isinstance(f, fixers.HTMLFixer))]
    assert runs.count(True) == 1


def test_sentinels_are_restored_in_text_and_attributes():
    out = run_fixer(
        fixers.RestoreMarkdownSentinels(),
        '<p><img alt="a poxyentityhex22zbpoxyentityhex22z itpoxyentityhex27zs" src="xpoxyentityat2x.png"/>'
        'poxyentityamplt; poxyentityhex3cz poxyentityhex2764z</p>',
    )
    assert out == '<p><img alt="a &quot;b&quot; it\'s" src="x@2x.png"/>&amp;lt; &lt; \N{HEAVY BLACK HEART}</p>'


def autolinks(*links) -> dict:
    context = Context.__new__(Context)
    context.autolinks = links
    context.code_blocks = config.CodeBlocks({}, {})
    compile_regexes(context)
    return {'autolinks': context.autolinks, 'any_groupless_autolink': context.any_groupless_autolink}


@pytest.mark.parametrize(
    'content,expected',
    [
        ('a foo b', 'a [foo.html|foo] b'),
        (' foo', ' [foo.html|foo]'),
        ('foo bar foo', '[foo.html|foo] [bar.html|bar] [foo.html|foo]'),
        # the first matching autolink has priority
        ('foo::bar', '[foobar.html|foo::bar]'),
        ('a &lt;foo&gt; &amp; b', 'a &lt;[foo.html|foo]&gt; &amp; b'),
        # a page does not link to itself
        ('page', 'page'),
        ('<a href="x.html">foo</a> <em>foo</em>', '<a href="x.html">foo</a> <em>[foo.html|foo]</em>'),
    ],
)
def test_autolinks_are_added_to_text(content, expected):
    links = autolinks(('foo::bar', 'foobar.html'), ('foo', 'foo.html'), ('bar', 'bar.html'), ('page', 'page.html'))
    expected = re.sub(r'\[(.+?)\|(.+?)\]', r'<a class="m-doc poxy-injected" href="\1">\2</a>', expected)
    # twice, because the matches for each string are remembered between pages
    fixer = fixers.AutoDocLinks()
    for _ in range(2):
        assert run_fixer(fixer, f'<p>{content}</p>', **links) == f'<p>{expected}</p>'


def test_autolinks_can_have_backreferences():
    links = autolinks(('x', 'x.html'), (r'(foo|bar)_\1', 'twice.html'))
    out = run_fixer(fixers.AutoDocLinks(), '<p>foo_bar bar_bar</p>', **links)
    assert out == '<p>foo_bar <a class="m-doc poxy-injected" href="twice.html">bar_bar</a></p>'


@pytest.fixture
def limited_replacements(monkeypatch):
    replace_tag = soup.replace_tag
    replacements = itertools.count(1)

    # an endless loop fails the test
    def limited_replace_tag(*args):
        assert next(replacements) <= 10
        return replace_tag(*args)

    monkeypatch.setattr(soup, 'replace_tag', limited_replace_tag)


@pytest.mark.usefixtures('limited_replacements')
@pytest.mark.parametrize(
    'expr,content,expected',
    [
        ('amp', 'a &amp; amp', 'a &amp; [amp]'),
        ('lt', 'a &lt; lt', 'a &lt; [lt]'),
        ('gt', 'a &gt; gt', 'a &gt; [gt]'),
        ('x<y>', '&lt;x&lt;y&gt;&gt;', '&lt;[x&lt;y&gt;]&gt;'),
    ],
)
def test_autolinks_do_not_match_inside_entities(expr, content, expected):
    out = run_fixer(fixers.AutoDocLinks(), f'<p>{content}</p>', **autolinks((expr, 'x.html')))
    expected = expected.replace('[', '<a class="m-doc poxy-injected" href="x.html">').replace(']', '</a>')
    assert out == f'<p>{expected}</p>'


@pytest.mark.usefixtures('limited_replacements')
@pytest.mark.parametrize(
    'expr,content,expected',
    [
        ('(?:foo)?', 'a, b', 'a, b'),
        ('(?:foo)?', 'a, foo b', 'a, [foo] b'),
        ('(foo)?', 'a, foo b', 'a, [foo] b'),
        (r'\b', '1, 2', '1, 2'),
        ('(?=,)', '1 , 2', '1 , 2'),
    ],
)
def test_autolinks_ignore_empty_matches(expr, content, expected):
    out = run_fixer(fixers.AutoDocLinks(), f'<p>{content}</p>', **autolinks((expr, 'x.html')))
    expected = expected.replace('[', '<a class="m-doc poxy-injected" href="x.html">').replace(']', '</a>')
    assert out == f'<p>{expected}</p>'


def test_autolinks_do_not_redirect_a_link_without_text():
    link = '<p><a class="m-doc" href="right.html"><img src="x.png"/></a></p>'
    assert run_fixer(fixers.AutoDocLinks(), link, **autolinks(('(?:foo)?', 'x.html'))) == link


def test_autolinks_correct_an_existing_link_to_the_wrong_page():
    link = '<p><a class="m-doc" href="{}">foo</a></p>'
    links = autolinks(('foo', 'foo.html'))
    out = run_fixer(fixers.AutoDocLinks(), link.format('wrong.html'), **links)
    assert out == '<p><a class="m-doc poxy-injected" href="foo.html">foo</a></p>'
    for right in ('foo.html', 'foo.html#x', '#x', 'page.html#x'):
        assert run_fixer(fixers.AutoDocLinks(), link.format(right), **links) == link.format(right)
