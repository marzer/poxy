#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the generated m.css conf.py and the post-processing of its output (poxy.pipeline.html).
"""

import bs4
import pytest
from utils import make_context

from poxy.pipeline.html import postprocess_html, preprocess_mcss_config
from poxy.utils import Error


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


def test_open_graph_metadata_is_a_property_and_can_be_replaced(tmp_path):
    ctx = make_context(tmp_path, "name = 'p'\nauthor = 'a'\n[meta_tags]\n'og:title' = 'x'\n'generator' = 'y'\n")
    head = bs4.BeautifulSoup(read_conf(ctx)['HTML_HEADER'], 'html.parser')
    for key_name, key, content in (
        ('property', 'og:title', 'x'),
        ('property', 'article:author', 'a'),
        ('name', 'generator', 'y'),
        ('name', 'twitter:title', 'p'),
    ):
        assert [tag['content'] for tag in head.select(f'[{key_name}="{key}"]')] == [content]
    assert head.select('[name^="og:"], [name^="article:"]') == []


def test_the_links_in_the_footer_are_escaped(tmp_path):
    uri = 'https://example.com/?a="""&copy=\'x'
    conf = read_conf(make_context(tmp_path, f'sponsor = {toml_literal(uri)}\n'))
    link = bs4.BeautifulSoup(conf['FINE_PRINT'], 'html.parser').find('a', class_='sponsor')
    assert isinstance(link, bs4.Tag)
    assert link['href'] == uri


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


def test_an_unknown_name_in_the_navbar_is_an_error(tmp_path):
    with pytest.raises(Error, match="navbar: 'clases' is not an index page"):
        read_conf(make_context(tmp_path, "navbar = ['classes', 'clases']\n"))


def test_every_name_of_an_index_page_is_accepted_in_the_navbar(tmp_path):
    ctx = make_context(tmp_path, "navbar = ['all']\n")
    ctx.compound_kinds.update(('class', 'concept', 'namespace', 'page', 'group', 'file'))
    ctx.has_macros = True
    conf = read_conf(ctx)
    names = [name for _, name, *_ in conf['LINKS_NAVBAR1'] + conf['LINKS_NAVBAR2'] if isinstance(name, str)]
    assert sorted(names) == ['annotated', 'concepts', 'files', 'macros', 'modules', 'namespaces', 'pages']


@pytest.mark.parametrize(
    'uri,icon,title',
    [
        ('https://discord.gg/abc', 'discord', 'Discord'),
        ('https://www.discord.com/invite/abc', 'discord', 'Discord'),
        ('https://matrix.to/#/#room:example.com', 'matrix', 'Matrix'),
        ('https://app.element.io/#/room/x', 'matrix', 'Matrix'),
        ('https://my-team.slack.com', 'slack', 'Slack'),
        ('https://notslack.com/', 'community', 'notslack.com'),
        ('https://Forum.example.com/discord.gg?a="b"&c', 'community', 'forum.example.com'),
    ],
)
def test_the_icon_of_a_community(tmp_path, uri, icon, title):
    conf = read_conf(make_context(tmp_path, f'navbar = []\ntheme = "custom"\ncommunity = {toml_literal(uri)}\n'))
    ((link, _),) = conf['LINKS_NAVBAR1']
    anchor = bs4.BeautifulSoup(link, 'html.parser').find('a')
    assert isinstance(anchor, bs4.Tag)
    assert (anchor['href'], anchor['title'], anchor['class']) == (uri, title, ['poxy-icon', icon])
    assert anchor.find('path') is not None


def test_communities_with_the_same_icon_have_unique_ids(tmp_path):
    uris = ['https://discord.gg/a', 'https://a.b', 'https://discord.gg/b', 'https://c.d']
    conf = read_conf(make_context(tmp_path, f"navbar = ['community']\ncommunity = {[*uris, uris[0]]}\n"))
    links = ''.join(link for link, _ in conf['LINKS_NAVBAR1'] + conf['LINKS_NAVBAR2'])
    soup = bs4.BeautifulSoup(links, 'html.parser')
    assert [a['href'] for a in soup.select('a[target]')] == uris
    ids = [tag['id'] for tag in soup.select('[id]')]
    assert len(ids) == len(set(ids)) >= len(uris)


@pytest.mark.parametrize('draft', [True, False])
def test_the_feed_is_only_linked_when_it_will_have_posts(tmp_path, draft):
    (tmp_path / 'blog').mkdir()
    (tmp_path / 'blog' / '2026-01-15_x.md').write_text(f'+++\ndraft = {str(draft).lower()}\n+++\n\n# X\n\nY.\n')
    conf = read_conf(make_context(tmp_path, "site_url = 'https://example.com'\n", drafts=True))
    assert ('feed.xml' in conf['HTML_HEADER']) is not draft
    assert ('feed.xml' in conf['FINE_PRINT']) is not draft


@pytest.mark.parametrize('theme,color', [('dark', '#2f363e'), ('auto', '#2f363e'), ('light', '#eaedf1')])
def test_a_theme_adds_its_scripts_and_colour(tmp_path, theme, color):
    conf = read_conf(make_context(tmp_path, f"theme = '{theme}'\naccent = '#f00'\n"))
    assert conf['THEME_COLOR'] == color
    header = conf['HTML_HEADER']
    # the script reads the colours, so the style has to come first
    assert header.index('--poxy-accent-hue') < header.index(f'initialize_theme("{theme}")')
    assert 'poxy/navigation.js' in header
    assert '<script defer src="poxy/poxy-page.js"></script>' in header


def test_navigation_is_not_loaded_without_a_sidebar(tmp_path):
    assert 'navigation.js' not in read_conf(make_context(tmp_path, 'sidebar = false\n'))['HTML_HEADER']


def test_a_custom_theme_adds_no_scripts_for_the_page_frame(tmp_path):
    conf = read_conf(make_context(tmp_path, "theme = 'custom'\naccent = '#f00'\n"))
    for text in ('navigation.js', 'initialize_theme', '--poxy-accent', 'speculationrules'):
        assert text not in conf['HTML_HEADER']
    assert 'THEME_COLOR' not in conf


def test_the_sidebar_has_the_pages_that_are_not_post_processed(tmp_path):
    ctx = make_context(tmp_path, html_exclude='^annotated')
    ctx.assets_dir.mkdir(parents=True)
    page = ctx.html_dir / 'annotated.html'
    text = (
        '<html><body><main><article><ul class="m-doc"><li>class <a class="m-doc" href="classfoo.html">foo</a></li></ul>'
        '</article></main></body></html>'
    )
    page.write_text(text, encoding='utf-8')
    postprocess_html(ctx, [page])
    assert page.read_text(encoding='utf-8') == text
    assert 'classfoo.html' in (ctx.assets_dir / 'navigation.js').read_text(encoding='utf-8')
