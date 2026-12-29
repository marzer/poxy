#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the data of the sidebar and the symbol previews (poxy.pipeline.navigation).
"""

import json
import typing
from types import SimpleNamespace

import pytest

from poxy.pipeline import navigation
from poxy.pipeline.navigation import Node, PageData


def read(content: str, name='classfoo.html') -> PageData:
    page = navigation.read_page(name, f'<html><body><main><article>{content}</article></main></body></html>')
    assert page is not None
    return page


def leaf(name: str, kind='class') -> Node:
    return Node(kind, name, f'{name}.html', [])


def test_a_page_without_an_article_has_no_data():
    assert navigation.read_page('old.html', '<html><body><p>moved</p></body></html>') is None


def test_the_symbols_of_an_index_page_are_read_as_a_tree():
    page = read(
        '''
        <ul class="m-doc">
          <li class="m-doc-collapsible">
            <a href="#" onclick="return toggle(this)">namespace</a> <a class="m-doc" href="ns.html">ns</a> <span class="m-doc">Brief with a <a class="m-doc" href="other.html">link</a>.</span>
            <ul class="m-doc"><li>class <a class="m-doc" href="a.html">a</a> <span class="m-doc"></span></li></ul>
          </li>
          <li>struct <a class="m-doc" href="b.html">b&lt;int&gt;</a></li>
        </ul>
        ''',
        name='annotated.html',
    )
    assert page.tree == [
        Node('namespace', 'ns', 'ns.html', [Node('class', 'a', 'a.html', [])]),
        Node('struct', 'b<int>', 'b.html', []),
    ]


def test_lists_on_other_pages_are_ignored():
    assert read('<ul class="m-doc"><li>class <a class="m-doc" href="a.html">a</a></li></ul>').tree == []


def test_previews_have_the_signature_and_the_brief():
    page = read(
        '''
        <h1>ns::<wbr/>foo <span class="m-thin">class</span>
          <div class="m-doc-include m-code">#include &lt;foo.h&gt;</div></h1>
        <p>The brief of the page.</p>
        <section class="m-doc-details" id="abc"><div>
          <h3><div class="m-doc-template">template &lt;typename T&gt;</div> void
              ns::foo::<wbr/><a class="m-doc-self" href="#abc">bar</a>(T value)</h3>
          <p>The brief   of <b>bar</b>.</p><p>More.</p>
        </div></section>
        <section class="m-doc-details" id="def"><div><h3>int x</h3><table><tr><td>no brief</td></tr></table></div></section>
        '''
    )
    assert page.previews == {
        '': ('ns::foo class', 'The brief of the page.'),
        'abc': ('template <typename T>\nvoid ns::foo::bar(T value)', 'The brief of bar.'),
        'def': ('int x', ''),
    }


def test_a_long_brief_is_cut_between_words():
    brief = read(f'<h1>x</h1><p>{"word, " * 100}</p>').previews[''][1]
    assert len(brief) <= 301
    assert brief.endswith('word\N{HORIZONTAL ELLIPSIS}')


def test_the_signature_in_a_preview_has_each_constraint_on_its_own_line():
    page = read(
        '''
        <h1><div class="m-doc-template">template &lt;typename T&gt;<div class="m-doc-requires">requires a&lt;T&gt;</div></div>
          foo<div class="m-doc-include">#include</div></h1>
        <section class="m-doc-details" id="abc"><div>
          <h3>void bar()<div class="m-doc-requires">requires b&lt;T&gt;</div></h3>
        </div></section>
        '''
    )
    assert page.previews == {
        '': ('template <typename T>\nrequires a<T>\nfoo', ''),
        'abc': ('void bar()\nrequires b<T>', ''),
    }


@pytest.mark.parametrize('lines, shown', [(3, 3), (12, 12), (13, 11)])
def test_the_preview_of_a_concept_has_its_definition(lines, shown):
    definition = ['<span>concept</span> x = requires {', *[f'    line {i};' for i in range(lines - 2)], '};']
    page = read(
        '<h1>ns::x concept</h1><p>The brief.</p><pre class="m-code m-doc-definition">'
        + '\n'.join(definition)
        + '</pre>'
    )
    signature, brief = page.previews['']
    assert brief == 'The brief.'
    result = signature.split('\n')
    assert result[0] == 'concept x = requires {'
    assert result[1] == '    line 0;'
    assert len(result) == (shown if shown == lines else shown + 1)
    assert result[-1] == ('};' if shown == lines else '\N{HORIZONTAL ELLIPSIS}')


def test_namespaces_and_concepts_are_merged_with_the_classes():
    trees = {
        'annotated.html': [Node('namespace', 'ns', 'ns.html', [leaf('b'), leaf('A')])],
        'namespaces.html': [Node('namespace', 'ns', 'ns.html', [Node('namespace', 'z', 'z.html', [])])],
        'concepts.html': [Node('namespace', 'ns', 'ns.html', [leaf('c', 'concept')])],
    }
    [(title, href, nodes)] = navigation.build_sections(trees)
    assert (title, href) == ('API', 'annotated.html')
    assert [n.name for n in nodes] == ['ns']
    assert [n.name for n in nodes[0].children] == ['z', 'A', 'b', 'c']


def test_the_sidebar_does_not_list_every_blog_post():
    trees = {
        'pages.html': [Node('', 'Blog', 'blog.html', [leaf('post')]), Node('', 'Guide', 'guide.html', [leaf('x')])]
    }
    [(_, _, nodes)] = navigation.build_sections(trees, blog_page='blog.html')
    assert [(n.name, len(n.children)) for n in nodes] == [('Blog', 0), ('Guide', 1)]


@pytest.mark.parametrize('sidebar', [True, False])
def test_the_data_is_written_as_scripts(tmp_path, sidebar):
    context = SimpleNamespace(
        assets_dir=tmp_path / 'poxy', sidebar=sidebar, blog_posts=[], blog=None, verbose_logger=None
    )
    pages = [
        PageData('annotated.html', [leaf('a')], {}),
        PageData('a.html', [], {'': ('a class', 'It says "\u00e4".')}),
    ]
    navigation.write_navigation(typing.cast(typing.Any, context), pages)

    path = tmp_path / 'poxy' / 'navigation.js'
    assert path.exists() == sidebar
    if sidebar:
        text = path.read_text(encoding='utf-8')
        assert json.loads(text[text.index('[') : text.rindex(';')]) == [
            ['API', 'annotated.html', [['class', 'a', 'a.html', []]]]
        ]

    assert [f.name for f in (tmp_path / 'poxy' / 'previews').iterdir()] == ['a.js']
    text = (tmp_path / 'poxy' / 'previews' / 'a.js').read_text(encoding='utf-8')
    assert text == 'poxy_add_previews("a.html", {"":["a class","It says \\"\u00e4\\"."]});\n'
