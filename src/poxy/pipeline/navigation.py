#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
The data behind the sidebar and the symbol previews, collected from the finished HTML pages.

It is written as scripts because a page opened from disk cannot fetch() a file.
"""

import json
import typing

import lxml.html

from ..project import Context
from ..utils import *

# index page -> title of its section in the sidebar
_SECTIONS = {r'pages.html': r'Pages', r'modules.html': r'Modules', r'annotated.html': r'API'}
# these list the same namespaces as annotated.html
_API_PAGES = (r'annotated.html', r'namespaces.html', r'concepts.html')
_INDEX_PAGES = {*_SECTIONS, *_API_PAGES}

_MAX_BRIEF_LENGTH = 300
_MAX_DEFINITION_LINES = 12


class Node(typing.NamedTuple):
    kind: str
    name: str
    href: str
    children: list


class PageData(typing.NamedTuple):
    name: str
    tree: list  # of Node, empty unless this is an index page
    previews: dict  # element id ('' for the page) -> (signature, brief)


# =======================================================================================================================
# extraction
# =======================================================================================================================


def _text(elem, exclude: str = '') -> str:
    """exclude: an xpath predicate for the elements to leave out"""
    path = r'.//text()' if not exclude else rf'.//text()[not(ancestor::*[{exclude}])]'
    return re.sub(r'\s+', r' ', ''.join(elem.xpath(path))).strip()


def _has_class(name: str) -> str:
    return rf"contains(concat(' ', normalize-space(@class), ' '), ' {name} ')"


def _clip(text: str) -> str:
    if len(text) <= _MAX_BRIEF_LENGTH:
        return text
    return text[:_MAX_BRIEF_LENGTH].rsplit(' ', 1)[0].rstrip(r'.,;:!?-') + '\u2026'


def _read_list(ul) -> list[Node]:
    nodes = []
    for li in ul.xpath(r'./li'):
        links = li.xpath(rf"./a[{_has_class('m-doc')}]")
        if not links:
            continue
        # the kind is plain text, or the text of the link that collapses the children
        kind = (li.text or '').strip() or ''.join(li.xpath(rf"./a[not({_has_class('m-doc')})]/text()")).strip()
        children = [node for child in li.xpath(r'./ul') for node in _read_list(child)]
        nodes.append(Node(kind, _text(links[0]), links[0].get(r'href', ''), children))
    return nodes


def _signature(heading) -> str:
    template, requires, include = (_has_class(rf'm-doc-{name}') for name in ('template', 'requires', 'include'))
    lines = [_text(e, exclude=requires) for e in heading.xpath(rf'.//*[{template}]')]
    lines += [_text(e) for e in heading.xpath(rf'.//*[{template}]//*[{requires}]')]
    lines += [_text(heading, exclude=rf'{template} or {requires} or {include}')]
    lines += [_text(e) for e in heading.xpath(rf'.//*[{requires}][not(ancestor::*[{template}])]')]
    return '\n'.join(lines)


def _preview(heading) -> tuple[str, str]:
    paragraphs = heading.xpath(r'following-sibling::*[1][self::p]')
    definitions = heading.xpath(rf"following-sibling::pre[{_has_class('m-doc-definition')}]")
    if definitions:
        lines = definitions[0].text_content().split('\n')
        signature = '\n'.join(
            lines if len(lines) <= _MAX_DEFINITION_LINES else [*lines[: _MAX_DEFINITION_LINES - 1], '\u2026']
        )
    else:
        signature = _signature(heading)
    return signature, _clip(_text(paragraphs[0])) if paragraphs else ''


def read_page(name: str, text: str) -> typing.Optional[PageData]:
    """name: file name, e.g. 'classfoo.html'"""
    articles = typing.cast(list, lxml.html.document_fromstring(text).xpath(r'/html/body/main/article'))
    if not articles:
        return None
    article = articles[0]

    tree = []
    if name in _INDEX_PAGES:
        lists = article.xpath(rf".//ul[{_has_class('m-doc')}][not(ancestor::ul)]")
        tree = [node for ul in lists for node in _read_list(ul)]

    previews = {}
    for heading in article.xpath(r'.//h1')[:1]:
        previews[''] = _preview(heading)
    for section in article.xpath(rf".//section[@id][{_has_class('m-doc-details')}]"):
        for heading in section.xpath(r'./div/h3')[:1]:
            previews[section.get(r'id')] = _preview(heading)
    return PageData(name, tree, previews)


# =======================================================================================================================
# output
# =======================================================================================================================


def _merge(*trees) -> list[Node]:
    """The nodes in any of the trees. Nodes with the same href are the same node."""
    merged: dict[str, Node] = {}
    for tree in trees:
        for node in tree:
            existing = merged.get(node.href)
            children = _merge(existing.children, node.children) if existing else node.children
            merged[node.href] = node._replace(children=children)
    return sorted(merged.values(), key=lambda n: (n.kind != r'namespace', n.name.casefold(), n.href))


def build_sections(trees: dict[str, list[Node]], blog_page: typing.Optional[str] = None) -> list:
    """trees: index page file name -> nodes"""

    def without_posts(nodes) -> list[Node]:
        return [n._replace(children=[] if n.href == blog_page else without_posts(n.children)) for n in nodes]

    sections = []
    for page, title in _SECTIONS.items():
        nodes = trees.get(page, [])
        if page == r'pages.html':
            nodes = without_posts(nodes)
        elif page in _API_PAGES:
            nodes = _merge(*[trees.get(p, []) for p in _API_PAGES])
        if nodes:
            sections.append((title, page, nodes))
    return sections


def _to_js(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def write_navigation(context: Context, pages: typing.Iterable[PageData]):
    pages = sorted(pages, key=lambda p: p.name)
    context.assets_dir.mkdir(exist_ok=True, parents=True)

    if context.sidebar:
        blog_page = rf'{context.blog.id}.html' if context.blog_posts else None
        sections = build_sections({p.name: p.tree for p in pages if p.tree}, blog_page)
        write_text(
            context.assets_dir / r'navigation.js',
            f'const poxy_navigation = {_to_js(sections)};\n',
            logger=context.verbose_logger,
        )

    previews_dir = context.assets_dir / r'previews'
    previews_dir.mkdir(exist_ok=True)
    for page in pages:
        if page.previews:
            write_text(
                previews_dir / rf'{Path(page.name).stem}.js',
                f'poxy_add_previews({_to_js(page.name)}, {_to_js(page.previews)});\n',
                logger=context.verbose_logger,
            )


__all__ = ['Node', 'PageData', 'read_page', 'build_sections', 'write_navigation']
