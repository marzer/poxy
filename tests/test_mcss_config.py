#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the generated m.css conf.py (poxy.pipeline.html.preprocess_mcss_config).
"""

import bs4
import pytest
from utils import doxygen_available, make_context

from poxy.pipeline.html import preprocess_mcss_config

pytestmark = pytest.mark.skipif(not doxygen_available(), reason='doxygen not found on PATH')


def read_conf(ctx) -> dict:
    preprocess_mcss_config(ctx)
    conf = {}
    exec(compile(ctx.mcss_conf_path.read_text(encoding='utf-8'), str(ctx.mcss_conf_path), 'exec'), conf)
    return conf


def toml_literal(value: str) -> str:
    return f"'''{value}'''"


def meta_content(conf: dict, name: str) -> str:
    tag = bs4.BeautifulSoup(conf['HTML_HEADER'], 'html.parser').find('meta', attrs={'name': name})
    assert isinstance(tag, bs4.Tag)
    return str(tag['content'])


@pytest.mark.parametrize('text', ['say "hello"', 'a <b> & c', r'C:\Users\new', r'ends with \ '.strip(), '"""'])
def test_metadata_round_trips(tmp_path, text):
    literal = toml_literal(text)
    ctx = make_context(
        tmp_path, f'name = {literal}\nauthor = {literal}\ndescription = {literal}\n[meta_tags]\nx = {literal}\n'
    )
    conf = read_conf(ctx)
    for name in ('twitter:title', 'author', 'description', 'x'):
        assert meta_content(conf, name) == text


def test_html_header_is_passed_through_verbatim(tmp_path):
    header = '<script>\nif (/\\bfoo\\n/.test("\\u0041")) {\n    f("""x""");\n}\n</script>'
    assert read_conf(make_context(tmp_path, f'html_header = {toml_literal(header)}\n'))['HTML_HEADER'].endswith(header)


def test_paths_with_quotes_are_passed_through_verbatim(tmp_path):
    root = tmp_path / "it's here"
    root.mkdir()
    (root / 'favicon.ico').write_bytes(b'x')
    ctx = make_context(root)
    conf = read_conf(ctx)
    assert conf['DOXYFILE'] == str(ctx.doxyfile_path)
    assert conf['FAVICON'] == str(root / 'favicon.ico')


def test_navbar_titles_are_escaped(tmp_path):
    ctx = make_context(tmp_path, "navbar = ['page_x', 'page_y.html']\n")
    x = {'filename': 'page_x.html', 'title': 'Q&A <notes>', 'kind': 'page'}
    ctx.compounds['page_x'] = x
    ctx.compound_pages['page_y.html'] = {**x, 'filename': 'page_y.html'}
    links = [link for link, _ in read_conf(ctx)['LINKS_NAVBAR1']]
    assert links == [
        '<a href="page_x.html">Q&amp;A &lt;notes&gt;</a>',
        '<a href="page_y.html">Q&amp;A &lt;notes&gt;</a>',
    ]


@pytest.mark.parametrize('draft', [True, False])
def test_the_feed_is_only_linked_when_it_will_have_posts(tmp_path, draft):
    (tmp_path / 'blog').mkdir()
    (tmp_path / 'blog' / '2026-01-15_x.md').write_text(f'+++\ndraft = {str(draft).lower()}\n+++\n\n# X\n\nY.\n')
    conf = read_conf(make_context(tmp_path, "site_url = 'https://example.com'\n", drafts=True))
    assert ('feed.xml' in conf['HTML_HEADER']) is not draft
    assert ('feed.xml' in conf['FINE_PRINT']) is not draft
