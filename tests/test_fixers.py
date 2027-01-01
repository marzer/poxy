#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the individual HTML and text fixers (poxy.fixers).
"""

import html
import itertools
import re
import typing
from pathlib import Path
from types import SimpleNamespace

import pytest
from bs4.element import Tag

from poxy import config, emoji, fixers, soup
from poxy.pipeline.xml import compile_regexes
from poxy.project import Context


def article(content: str) -> soup.HTMLDocument:
    return soup.HTMLDocument(
        f'<html><body><main><article><div><div><div>{content}</div></div></div></article></main></body></html>'
    )


def run_fixer(fixer, content: str, path='page.html', **context_attrs) -> str:
    doc = article(content)
    context = SimpleNamespace(**{"emoji": emoji.Database(), "old_anchors": {}, "site_url": "", **context_attrs})
    fixer(typing.cast(typing.Any, context), doc, Path(path))
    assert doc.article_content is not None
    return doc.article_content.decode_contents()


def run_text_fixer(fixer, text: str) -> str:
    return fixer(typing.cast(typing.Any, None), text, Path('page.html'))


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
        ('<div><p>[parent_set_class x]</p>[set_class y]</div>', '<div class="x"><p></p></div>'),
        ('<p>&lt;T&gt; &amp;lt; [entity nbsp]</p>', '<p>&lt;T&gt; &amp;lt; \N{NO-BREAK SPACE}</p>'),
        ('<p>[span][/span] a [span]b[/span]</p>', '<p><span></span> a <span>b</span></p>'),
        ('<p><code>v[i]</code> [i]a[/i]</p>', '<p><code>v[i]</code> <i>a</i></p>'),
        ('<p>[b]a <code>[/b]</code> c[/b]</p>', '<p><b>a <code>[/b]</code> c</b></p>'),
        ('<p>[b]a <a title="[/b]">b</a>[/b]</p>', '<p><b>a <a title="[/b]">b</a></b></p>'),
    ],
)
def test_custom_tags_are_substituted(text, expected):
    assert run_fixer(fixers.CustomTags(), text) == expected


@pytest.mark.parametrize(
    'text',
    [
        '<pre>[b]a[/b] <span>[emoji tada]</span></pre>',
        '<code>[b]a[/b]</code>',
        '<div><ul><li><pre>[b]a[/b]</pre></li></ul></div>',
        '<p title="[b]a[/b]">c</p>',
    ],
)
def test_custom_tags_in_code_and_attributes_are_ignored(text):
    assert run_fixer(fixers.CustomTags(), text) == text


def test_every_parent_parent_tag_in_a_string_applies_to_the_same_element():
    out = run_fixer(
        fixers.CustomTags(),
        '<section><section><div><p>a [parent_parent_add_class one][parent_parent_add_class two] b</p></div></section></section>',
    )
    assert out == '<section><section><div class="one two"><p>a  b</p></div></section></section>'


@pytest.mark.parametrize('prefix', ['parent_parent_set', 'set_parent_parent'])
def test_parent_parent_tags_set_the_attributes_and_the_name_of_an_element(prefix):
    tags = f'[{prefix}_class x][{prefix}_id y][{prefix}_name aside]'
    out = run_fixer(fixers.CustomTags(), f'<section><div><p>a {tags}b</p></div></section>')
    assert out == '<section><aside class="x" id="y"><p>a b</p></aside></section>'


@pytest.mark.parametrize(
    'key,codepoints', [('gb', '\U0001f1ec\U0001f1e7'), ('us', '\U0001f1fa\U0001f1f8'), ('de', '\U0001f1e9\U0001f1ea')]
)
def test_flag_emoji_keep_their_codepoint_order(key, codepoints):
    assert run_fixer(fixers.CustomTags(), f'<p>[emoji {key}]</p>') == f'<p>{codepoints}\ufe0f</p>'


@pytest.mark.parametrize(
    'codepoints,expected',
    [
        ((0x1F468, 0x1F4BB), '\U0001f468\u200d\U0001f4bb\ufe0f'),
        ((0x31, 0x20E3), '1\ufe0f\u20e3'),
        (0x1F389, '\U0001f389\ufe0f'),
    ],
)
def test_the_parts_of_an_emoji_are_joined(codepoints, expected):
    assert html.unescape(str(emoji.Emoji('x', codepoints, ''))) == expected


def test_links_ignores_root_relative_links():
    link = '<a href="/other/index.html">x</a>'
    assert run_fixer(fixers.Links(), f'<p>{link}</p>') == f'<p>{link}</p>'


def test_links_replaces_a_link_to_a_missing_local_file(tmp_path):
    out = run_fixer(fixers.Links(), '<p><a href="missing.html">x</a></p>', tmp_path / 'page.html')
    assert out == '<p><span class="poxy-dead-link">x</span></p>'


@pytest.mark.parametrize(
    'path,expected',
    [
        ('foo/bar.h', 'bar.h'),
        ('other/bar.h', 'other/bar.h'),
        ('/src/include/foo/bar.h', 'bar.h'),
        ('/src/other/bar.h', 'other/bar.h'),
    ],
)
def test_strip_includes_removes_a_path_prefix(path, expected):
    include = '<div class="m-doc-include"><a class="cpf" href="bar_8h.html">&lt;{}&gt;</a></div>'
    sources = SimpleNamespace(include_roots=['/src/include/', '/src/'], strip_includes=['foo/'])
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


def test_the_text_around_a_code_block_keeps_its_order():
    code = '<code class="m-code">{}</code>'
    out = run_fixer(fixers.CodeBlocks(), f'<p id="i" class="c">a {code.format("x")} b {code.format("y")} d</p>')
    assert out == (
        '<p class="c" id="i">a</p><pre class="m-code">x</pre>'
        '<p class="c">b</p><pre class="m-code">y</pre><p class="c">d</p>'
    )


def compiled_context(*autolinks) -> Context:
    context = Context.__new__(Context)
    context.autolinks = autolinks
    context.code_blocks = config.CodeBlocks({}, {})
    compile_regexes(context)
    return context


def test_multi_line_comments_in_code_blocks_are_joined():
    comment = '<span class="o">/!*</span> <span class="n">{}</span> <span class="o">*!/</span>'
    code = '<pre class="m-code">{}<span class="o">*</span>{}<span class="o">/!*</span> <span class="n">c</span></pre>'
    out = run_fixer(
        fixers.CodeBlocks(),
        code.format(comment.format('a'), comment.format('b')),
        code_blocks=compiled_context().code_blocks,
    )
    joined = '<span class="cm">/* {} */</span>'
    assert out == code.format(joined.format('a'), joined.format('b'))


@pytest.mark.parametrize('namespace,name', [('glm', 'vec3'), ('foo', 'size_type'), ('foo', 'bar')])
def test_a_call_of_a_symbol_in_an_unknown_namespace_is_a_function(namespace, name):
    code = (
        '<pre class="m-code"><span class="n">{}</span><span class="o">::</span><span class="{}">{}</span>'
        '<span class="p">(</span><span class="mi">1</span><span class="p">)</span></pre>'
    )
    out = run_fixer(fixers.CodeBlocks(), code.format(namespace, 'n', name), code_blocks=compiled_context().code_blocks)
    assert out == code.format(namespace, 'nf', name)


@pytest.mark.parametrize('content', ['<p>a tabs[tab] b</p>', '<pre>[tabs]</pre>', '<p><code>[tabs]</code></p>'])
def test_tab_markers_in_code_are_ignored(content):
    # the context has no warning()
    content = f'{content}<p>x</p>'
    assert run_fixer(fixers.TabBlocks(), content) == content
    widget = run_fixer(fixers.TabBlocks(), f'{content}<p>[tabs]</p><p>[tab a]</p><p>b</p><p>[/tabs]</p>')
    assert widget.startswith(f'{content}<div class="poxy-tabs"')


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
    context = compiled_context(*links)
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
        ('page <code>foo</code> foo', 'page <code>[foo.html|foo]</code> [foo.html|foo]'),
        ('<!--foo--><script>foo</script><style>foo</style>', '<!--foo--><script>foo</script><style>foo</style>'),
        ('<svg><text>foo</text></svg>', '<svg><text>foo</text></svg>'),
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
def limited_links(monkeypatch):
    new_tag = soup.HTMLDocument.new_tag
    links = itertools.count(1)

    # an endless loop fails the test
    def limited_new_tag(*args, **kwargs):
        assert next(links) <= 10
        return new_tag(*args, **kwargs)

    monkeypatch.setattr(soup.HTMLDocument, 'new_tag', limited_new_tag)


@pytest.mark.usefixtures('limited_links')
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


@pytest.mark.usefixtures('limited_links')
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


def test_an_existing_link_is_compared_with_the_first_autolink_that_matches():
    links = autolinks(('foo', 'foo.html#x'), ('fo+', 'other.html'))
    link = '<p><a class="m-doc" href="foo.html#x">foo</a></p>'
    assert run_fixer(fixers.AutoDocLinks(), link, **links) == link


@pytest.mark.parametrize(
    'content,expected',
    [
        ('<p></p><p>a<span class="m-text"></span>b</p>', '<p>ab</p>'),
        ('<p>a<span></span>b</p>', '<p>ab</p>'),
        ('<p id="x"></p><span class="fa fa-star"></span>', None),
        ('<pre class="m-code">a<span class="w"></span></pre>', '<pre class="m-code">a</pre>'),
    ],
)
def test_empty_tags_are_removed_unless_they_have_a_purpose(content, expected):
    assert run_fixer(fixers.EmptyTags(), content) == (content if expected is None else expected)


@pytest.mark.parametrize(
    'prefix,expected',
    [
        ('template &lt;typename T&gt; foo::', None),
        ('foo&lt;T&gt;::bar&lt;U&gt;::', 'foo::bar::'),
        ('foo&lt;bar&lt;T&gt;, (1 &gt; 2)&gt;::', 'foo::'),
        ('foo::', None),
    ],
)
def test_template_arguments_are_removed_from_the_prefix_of_a_symbol(prefix, expected):
    span = '<h3><span class="m-doc-details-prefix">{}</span>x</h3>'
    out = run_fixer(fixers.RemoveTemplateNoise(), span.format(prefix))
    assert out == span.format(prefix if expected is None else expected)


FRAME = '''<html lang="en"><body><header><nav id="navigation"><div id="m-navbar-collapse">
<a class="m-doc-search-icon"><svg></svg></a></div></nav></header>
<main><article><div><div><div><h1>x</h1><nav class="m-block m-default"><h3>Contents</h3></nav></div></div></div></article></main>
<div id="search"><a href="#!"></a><div class="m-doc-search-header"><div>Tab</div><div id="search-symbolcount"></div></div></div>
<footer><nav></nav></footer></body></html>'''


def add_frame(**context_attrs) -> soup.HTMLDocument:
    doc = soup.HTMLDocument(FRAME)
    context = SimpleNamespace(**{'theme': 'dark', 'sidebar': True, **context_attrs})
    fixers.PageFrame()(typing.cast(typing.Any, context), doc, Path('page.html'))
    return doc


@pytest.mark.parametrize('theme,expected', [('dark', 'dark'), ('auto', 'dark'), ('light', 'light')])
def test_a_page_has_a_theme_without_javascript(theme, expected):
    root = add_frame(theme=theme).html
    assert root is not None
    assert root['class'] == [f'poxy-theme-{expected}']


def test_the_skip_link_is_first_and_goes_to_the_article():
    body = add_frame().body
    assert body is not None
    link = body.find(True)
    assert isinstance(link, Tag)
    assert link['class'] == 'poxy-skip-link'
    target = body.select_one(str(link['href']))
    assert target is not None and target.name == 'main'


def test_the_landmarks_of_a_page_have_different_names():
    body = add_frame().body
    assert body is not None
    assert [nav['aria-label'] for nav in soup.find_tags(body, 'nav')] == ['Main', 'Site', 'Contents', 'Footer']


def test_the_sidebar_is_hidden_until_a_script_fills_it():
    body = add_frame().body
    assert body is not None
    sidebar = body.select_one('header + nav#poxy-sidebar[hidden]')
    assert sidebar is not None
    assert str(sidebar.next_sibling) == '<script>install_sidebar();</script>'


@pytest.mark.parametrize('name,wide', [('poxy-iframe-full', True), ('poxy-iframe', False)])
def test_only_a_page_with_a_full_width_iframe_is_wide(name, wide):
    doc = soup.HTMLDocument(FRAME.replace('<h1>x</h1>', f'<h1>x</h1><iframe class="{name}"></iframe>'))
    fixers.PageFrame()(typing.cast(typing.Any, SimpleNamespace(theme='dark', sidebar=True)), doc, Path('page.html'))
    assert doc.html is not None
    assert ('poxy-wide' in doc.html['class']) is wide


def test_the_backdrop_of_the_search_has_a_name():
    body = add_frame().body
    assert body is not None
    backdrop = body.select_one('#search > a')
    assert backdrop is not None and backdrop['aria-label'] == 'Close the search'


def test_only_the_script_of_the_search_index_is_removed():
    search = '<script src="search-v2.js"></script>'
    page = f'{search}\n<script async="async" src="searchdata-v2.js"></script>\n<footer></footer>'
    out = fixers.RemoveSearchIndexScript()(typing.cast(typing.Any, None), page, Path('page.html'))
    assert out == f'{search}\n<footer></footer>'


def test_the_sidebar_can_be_disabled():
    assert 'sidebar' not in str(add_frame(sidebar=False))


def test_a_custom_theme_only_gets_the_new_search_keys():
    text = str(add_frame(theme='custom'))
    assert '<kbd>Ctrl K</kbd>' in text
    assert re.search(r'poxy-(theme|sidebar|skip|search-label)', text) is None


def test_the_text_of_an_injected_svg_is_kept(tmp_path):
    (tmp_path / 'badge.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>')
    out = run_fixer(
        fixers.InjectSVGs(), '<p><img alt="C++17" src="badge.svg"/></p>', path=tmp_path / 'x.html', verbose_logger=None
    )
    assert '<img' not in out
    assert 'aria-label="C++17"' in out and 'role="img"' in out


@pytest.mark.parametrize(
    'attrs,sizes,view_box',
    [
        ('', ['100', '50'], None),
        ('width="20"', ['20'], '0 0 100 50'),
        ('style="max-width: 20px"', ['100', '50'], None),
        ('style="border: 0; width: 20px"', [], '0 0 100 50'),
    ],
)
def test_the_size_of_an_image_replaces_the_size_of_the_injected_svg(tmp_path, attrs, sizes, view_box):
    (tmp_path / 'x.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50"></svg>')
    doc = article(f'<p><img {attrs} title="t" src="x.svg"/></p>')
    context = typing.cast(typing.Any, SimpleNamespace(verbose_logger=None))
    fixers.InjectSVGs()(context, doc, tmp_path / 'page.html')
    assert doc.body is not None
    svg = doc.body.find('svg')
    assert isinstance(svg, Tag)
    assert [svg[name] for name in ('width', 'height') if name in svg.attrs] == sizes
    assert svg.get('viewBox') == view_box
    assert svg['title'] == 't' and 'src' not in svg.attrs


@pytest.mark.parametrize('size,injected', [(100, True), (20000, False)])
def test_only_an_svg_that_is_not_injected_opens_in_the_lightbox(tmp_path, size, injected):
    (tmp_path / 'x.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg"><text>{"x" * size}</text></svg>')
    img = '<img src="x.svg"/>'
    out = run_fixer(fixers.InjectSVGs(), img, path=tmp_path / 'page.html', verbose_logger=None)
    out = run_fixer(fixers.Lightbox(), out, lightbox=True)
    assert ('<svg' in out) is injected
    assert (out == f'<a class="poxy-lightbox" href="x.svg">{img}</a>') is not injected


@pytest.mark.parametrize(
    'content,expected',
    [
        ('<p>f() -&gt; <a>x</a></p>', '<p>f()\u00a0\u2192\u00a0<a>x</a></p>'),
        ('<p>f() const -&gt; x</p>', '<p>f() const\u00a0\u2192\u00a0x</p>'),
        ('<pre>f() -&gt; x</pre><code>f() -&gt; x</code>', '<pre>f() -&gt; x</pre><code>f() -&gt; x</code>'),
    ],
)
def test_an_arrow_outside_code_has_one_space_after_it(content, expected):
    assert run_fixer(fixers.ReturnTypes(), content) == expected


@pytest.mark.parametrize(
    'href,expected',
    [
        ('https://example.com/p/other.html', 'other.html'),
        ('https://example.com/p/other.html#a', 'other.html#a'),
        ('https://example.com/p/page.html#a', '#a'),
        ('https://example.com/p', 'index.html'),
        ('https://example.com/p/', 'index.html'),
        ('https://example.com/p/#a', 'index.html#a'),
        ('https://example.com/p/missing.html', None),
        ('https://example.com/p/other.html?q', None),
        ('https://example.com/p/dir/', None),
        ('https://example.com/pp', None),
        ('https://example.com/', None),
    ],
)
def test_links_to_the_published_website_become_relative(tmp_path, href, expected):
    for page in ('index.html', 'other.html', 'page.html'):
        (tmp_path / page).touch()
    (tmp_path / 'dir').mkdir()
    out = run_fixer(
        fixers.Links(),
        f'<p id="a"><a href="{href}" target="_blank">x</a></p>',
        tmp_path / 'page.html',
        site_url='https://example.com/p',
    )
    attributes = f'href="{expected}"' if expected else f'class="poxy-external" href="{href}" target="_blank"'
    assert out == f'<p id="a"><a {attributes}>x</a></p>'


A, B, OTHER = (f'<a href="{name}.html">{name}</a>' for name in 'abo')


@pytest.mark.parametrize(
    'content,expected',
    [
        (f'<ul><li>{A}</li> <li> {B} </li></ul>', True),
        (f'<ul><li>{A}<ul><li>{B}</li></ul></li></ul>', True),
        (f'<ul><li>{A}</li><li>{OTHER}</li></ul>', False),
        (f'<ul><li>{A} text</li><li>{B}</li></ul>', False),
        (f'<ul><li>text {A}</li></ul>', False),
        (f'<ul><li>{A} {B}</li></ul>', False),
        (f'<ul><li>{A}</li><li></li></ul>', False),
    ],
)
def test_only_a_list_of_subpages_has_the_style_of_an_index_page(content, expected):
    out = run_fixer(fixers.SubpageLists(), content, 'p.html', subpages={'p.html': {'a.html', 'b.html'}})
    assert out == (content.replace('<ul>', '<ul class="m-doc">') if expected else content)
    assert run_fixer(fixers.SubpageLists(), content, 'q.html', subpages={'p.html': {'a.html', 'b.html'}}) == content


@pytest.mark.parametrize('has_banner', [True, False])
@pytest.mark.parametrize('has_main_page_badges', [True, False])
def test_the_badges_are_below_the_banner_or_the_title(has_banner, has_main_page_badges):
    out = run_fixer(
        fixers.Banner(),
        '<h1>x</h1><img src="a.png"/><p>y</p>' if has_banner else '<h1>x</h1><p>y</p>',
        'index.html',
        badges=(('b', 'b.svg', ''),),
        has_main_page_badges=has_main_page_badges,
        banner='',
    )
    header = '<img id="poxy-main-banner" src="a.png"/>' if has_banner else '<h1>x</h1>'
    badges = '<div id="poxy-badges"><span><img alt="b" src="b.svg"/></span></div>'
    assert out == header + (badges if has_banner or has_main_page_badges else '') + '<p>y</p>'


@pytest.mark.parametrize(
    'content,expected',
    [
        ('<h1>x</h1>', '<img alt="p" class="m-image" id="poxy-main-banner" src="b.svg"/>'),
        ('<h1>x</h1><img alt="a" src="a.png"/>', '<img alt="a" id="poxy-main-banner" src="b.svg"/>'),
        (
            '<h1>x</h1><h2>y</h2><img src="a.png"/>',
            '<img alt="p" class="m-image" id="poxy-main-banner" src="b.svg"/><h2>y</h2><img src="a.png"/>',
        ),
    ],
)
def test_the_banner_of_the_config_replaces_the_title_and_the_banner_of_the_page(content, expected):
    assert run_fixer(fixers.Banner(), content, 'index.html', banner='b.svg', badges=(), name='p') == expected


@pytest.mark.parametrize(
    'page,expected',
    [
        ('a.html', '<script>redirect_old_anchors({"x": "b.html#\\u003c", "y": "c.html"});</script>'),
        ('b.html', ''),
        ('old.html', ''),
    ],
)
def test_a_page_has_the_redirects_of_its_old_anchors(page, expected):
    doc = soup.HTMLDocument('<html><head></head><body></body></html>')
    redirects = {'a.html#x': 'b.html#<', 'a.html#y': 'c.html', 'old.html': 'a.html'}
    fixers.Redirects()(typing.cast(typing.Any, SimpleNamespace(redirects=redirects)), doc, Path(page))
    assert doc.head is not None and doc.head.decode_contents() == expected
