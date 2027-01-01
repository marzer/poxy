#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
'Fixer' function objects used during various post-process steps.
"""

import html
import json
import typing
from typing import Union

from bs4.element import NavigableString, Tag

from . import blog, soup
from .mdfilter import restore_entities, slugify
from .pipeline.fixups import DEDUCED_AUTO_RETURN_TYPE, SECTION_TITLE_CODE_BEGIN, SECTION_TITLE_CODE_END
from .project import Context
from .svg import SVG
from .utils import *

# =======================================================================================================================
# base classes
# =======================================================================================================================


class HTMLFixer:
    '''
    Changes a parsed page. Fixers look for text in one string at a time. A fixer that can leave two strings next to
    each other has to call doc.smooth().
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path) -> None:
        raise NotImplementedError


class PlainTextFixer:
    '''
    Changes the source of a page, and returns it.
    '''

    def __call__(self, context: Context, text: str, path: Path) -> str:
        raise NotImplementedError


# =======================================================================================================================
# HTML post-processes
# =======================================================================================================================

# yapf: disable

PAIRED_TAG_NAMES = regex_trie(
    r'aside',
    r'code',
    r'div',
    r'p',
    r'pre',
    r'span',
    r'aside',
    r'b',
    r'center',
    r'em',
    r'h1',
    r'h2',
    r'h3',
    r'h4',
    r'h5',
    r'h6',
    r'i',
    r'li',
    r'ol',
    r'strong',
    r'u',
    r'ul',
)
PAIRED_TAGS = re.compile(
    r'\[\s*'
    + rf'({PAIRED_TAG_NAMES})(?=[\s\]])\s*'  # group 1: tag name
    + r'([^\]]*?)\s*'  # group 2: tag attributes
    + r'\]'
    + r'(.*?)'  # group 3: tag content
    + r'\[\s*/\s*\1\s*\]',  # closer
    re.I | re.S,
)
# a closer can be split between two strings
PAIRED_TAG_CLOSER_START = re.compile(r'\[\s*(?:/|\Z)')

SINGLE_TAG_NAMES = regex_trie(
    r'add_class',
    r'add_parent_class',
    r'add_parent_parent_class',
    r'htmlentity',
    r'entity',
    r'emoji',
    r'img',
    r'li',
    r'ol',
    r'parent_add_class',
    r'parent_parent_add_class',
    r'parent_parent_remove_class',
    r'parent_parent_set_class',
    r'parent_parent_set_id',
    r'parent_parent_set_name',
    r'parent_remove_class',
    r'parent_set_class',
    r'parent_set_id',
    r'parent_set_name',
    r'remove_class',
    r'remove_parent_class',
    r'remove_parent_parent_class',
    r'set_class',
    r'set_id',
    r'set_name',
    r'set_parent_class',
    r'set_parent_id',
    r'set_parent_name',
    r'set_parent_parent_class',
    r'set_parent_parent_id',
    r'set_parent_parent_name',
    r'ul',
)
SINGLE_TAGS = re.compile(
    r'\[\s*'
    + rf'({SINGLE_TAG_NAMES})(?=[\s\]])\s*'  # group 1: tag name
    + r'([^\]]*?)\s*'  # group 2: tag attributes
    + r'\]',
    re.I | re.S,
)

TAG_PARENT_NAMES = (
    r'dd', r'p', r'h1', r'h2', r'h3', r'h4', r'h5', r'h6', r'li', r'aside', r'td', r'div', r'span', r'a', r'i', r'u',
    r'b',
)

# yapf: enable


class CustomTags(HTMLFixer):
    '''
    Modifies HTML using custom square-bracket [tags].
    '''

    __hex_entity = re.compile(r'(?:[0#]?[xX])?([a-fA-F0-9]+)')
    __markup = re.compile(r'<(pre|code|script|style|svg)\b.*?</\1>|<!--.*?-->|<[^>]*>', re.S)
    # a noncharacter never occurs in text
    __hidden = '\ufdd0'

    @staticmethod
    def __paired_tag_to_html(m) -> str:
        name = m[1].lower()
        return rf'<{name}{rf" {m[2]}" if m[2] else ""}>{m[3].strip()}</{name}>'

    @classmethod
    def __single_tag_to_html(cls, m, commands: list, context: Context) -> str:
        '''
        Returns the HTML that replaces a tag. A tag that modifies an element is added to the commands.
        '''
        name = m[1].lower()
        attrs = m[2]
        if name in (r'img', r'li', r'ol', r'ul'):
            return rf'<{name}{rf" {attrs}" if attrs else ""}>'
        if not attrs:
            return ''
        if name in (r'htmlentity', r'entity'):
            codepoint = cls.__hex_entity.fullmatch(attrs)
            if codepoint and int(codepoint[1], 16) <= 0x10FFFF:
                return rf'&#x{codepoint[1]};'
            return rf'&{attrs};'
        if name == r'emoji':
            emoji = None
            for base in (16, 10):
                try:
                    emoji = emoji or context.emoji[int(attrs, base)]
                except ValueError:
                    pass
            return str(emoji or context.emoji[attrs] or '')
        commands.append((name, html.unescape(attrs)))
        return ''

    @staticmethod
    def __outermost_parents(nodes: list) -> list[Tag]:
        # a match in a nested tag is always a match in the outermost one too
        parents = []
        pending = [*reversed(nodes)]
        while pending:
            node = pending.pop()
            if not isinstance(node, Tag) or not node.contents:
                continue
            if node.name in TAG_PARENT_NAMES:
                parents.append(node)
            elif node.name not in soup.CODE_TAGS:
                pending += reversed(node.contents)
        return parents

    def __replace_paired_tags(self, content: Tag):
        pending = self.__outermost_parents(content.contents)
        while pending:
            tag = pending.pop(0)
            if not any(PAIRED_TAG_CLOSER_START.search(s) for s in soup.prose_strings(tag)):
                continue
            source = str(tag)
            hidden = (m[0] for m in self.__markup.finditer(source))
            text, replacements = PAIRED_TAGS.subn(self.__paired_tag_to_html, self.__markup.sub(self.__hidden, source))
            if replacements:
                source = re.sub(self.__hidden, lambda _: next(hidden), text)
                pending = self.__outermost_parents(soup.replace_tag(tag, source)) + pending

    @staticmethod
    def __run_command(command: str, value: str, target: Tag):
        if command == r'add_class':
            soup.add_class(target, value.split())
        elif command == r'remove_class':
            soup.remove_class(target, value.split())
        elif command == r'set_class':
            soup.set_class(target, value.split())
        elif command == r'set_name':
            target.name = value
        elif command == r'set_id':
            target['id'] = value

    def __replace_single_tags(self, string: NavigableString, context: Context):
        commands = []
        source = SINGLE_TAGS.sub(
            lambda m: self.__single_tag_to_html(m, commands, context), html.escape(string, quote=False)
        )
        parent = string.parent
        if string.previous_sibling is not None and source[:1].isspace():
            string.insert_before(' ')
        nodes = soup.replace_tag(string, source)
        if parent is not None and parent.name == 'p' and not parent.contents:
            parent = parent.parent

        for name, value in commands:
            target = parent
            if name.count(r'parent_') == 2:
                target = parent.parent if parent is not None else None
            elif r'parent_' not in name and nodes:
                target = nodes[0] if len(nodes) == 1 else None
                if isinstance(target, NavigableString):
                    target = target.parent
            if target is not None:
                self.__run_command(name.replace(r'parent_', ''), value, target)

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        content = doc.article_content
        if content is None or not any('[' in s for s in soup.prose_strings(content)):
            return

        self.__replace_paired_tags(content)
        doc.smooth()

        while True:
            # the tags in an element are applied before the tags in its descendants
            strings = [
                s
                for tag in soup.find_tags(content, TAG_PARENT_NAMES)
                for s in tag.contents
                if type(s) is NavigableString
                and SINGLE_TAGS.search(s)
                and tag.find_parent([*soup.CODE_TAGS, 'svg']) is None
            ]
            if not strings:
                break
            for string in strings:
                self.__replace_single_tags(string, context)
            doc.smooth()


class TabBlocks(HTMLFixer):
    '''
    Restructures the [tabs] / [tab title] / [/tabs] marker paragraphs (emitted by the @tabs / @tab /
    @endtabs aliases) into a pure-CSS tabbed content widget. The markers must sit within a single
    description block, with the [tab] markers and their content as siblings between [tabs] and [/tabs].
    '''

    __begin = re.compile(r'^\s*\[\s*tabs\s*\]\s*$', re.I)
    __tab = re.compile(r'^\s*\[\s*tab\b\s*([^\]]*?)\s*\]\s*$', re.I)
    __end = re.compile(r'^\s*\[\s*/\s*tabs\s*\]\s*$', re.I)
    __begin_or_end = re.compile(r'\[\s*/?\s*tabs\s*\]', re.I)
    # 'x[tab]' is an index
    __any = re.compile(r'(?<!\w)\[\s*(?:/\s*tabs\s*|tabs\s*|tab\b[^\]]*)\]', re.I)

    @staticmethod
    def __match(tag: Tag, pattern: re.Pattern) -> typing.Optional[re.Match]:
        '''
        Matches a paragraph that is a marker. The title in a marker can have code.
        '''
        if tag.name != 'p' or not any('[' in s for s in soup.prose_strings(tag)):
            return None
        return pattern.match(tag.get_text())

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        content = doc.article_content
        if content is None or not any(self.__begin_or_end.search(s) for s in soup.prose_strings(content)):
            return

        group_index = 0
        for opener in [p for p in soup.find_tags(content, 'p') if self.__match(p, self.__begin)]:
            # walk siblings from the opener to the matching [/tabs], collecting the elements between
            closer = None
            between = []
            for sibling in opener.next_siblings:
                if not isinstance(sibling, Tag):
                    continue
                if self.__match(sibling, self.__end):
                    closer = sibling
                    break
                between.append(sibling)

            if closer is None:
                context.warning(rf'[tabs] without a matching [/tabs] in {path.name}')
                soup.destroy_node(opener)
                continue

            # partition the elements into tabs, splitting at each [tab title] marker
            markers = []  # the [tab] marker paragraphs, to remove once consumed
            tabs = []  # [title, [content nodes]]
            for node in between:
                m = self.__match(node, self.__tab)
                if m is not None:
                    markers.append(node)
                    tabs.append([m[1].strip() or rf'Tab {len(tabs) + 1}', []])
                elif tabs:
                    tabs[-1][1].append(node)

            # without any tabs, only the markers are removed
            if tabs:
                group_index += 1
                group_id = rf'poxy-tabs-{group_index}'
                container = doc.new_tag('div', before=opener, class_='poxy-tabs')
                container['id'] = group_id
                for i, (title, nodes) in enumerate(tabs):
                    radio_id = rf'{group_id}-{i}'
                    radio = doc.new_tag('input', parent=container, class_='poxy-tab-radio')
                    radio['type'] = 'radio'
                    radio['name'] = group_id
                    radio['id'] = radio_id
                    if i == 0:
                        radio['checked'] = ''
                    label = doc.new_tag('label', parent=container, string=title, class_='poxy-tab-label')
                    label['for'] = radio_id
                    panel = doc.new_tag('div', parent=container, class_='poxy-tab-panel')
                    for node in nodes:
                        panel.append(node.extract())

            for node in (opener, closer, *markers):
                soup.destroy_node(node)

        # any markers still present were not in well-formed standalone paragraphs (usually because the
        # author did not separate @tabs/@tab/@endtabs with blank lines, so doxygen merged them into one
        # paragraph). strip them so raw markers never leak into the output, and warn.
        leftovers = [s for s in soup.prose_strings(content) if self.__any.search(s)]
        if leftovers:
            for s in leftovers:
                s.replace_with(NavigableString(self.__any.sub('', s)))
            context.warning(
                rf'malformed tabbed content block in {path.name}: '
                rf'separate @tabs, @tab and @endtabs with blank lines'
            )
        doc.smooth()


class StripIncludes(HTMLFixer):
    '''
    Strips #include <paths/to/headers.h> based on context.sources.include_roots and context.sources.strip_includes.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        if doc.article is None:
            return
        for include_div in soup.find_tags(doc.article, r'div', r'm-doc-include'):
            anchor = include_div.find('a', href=True, class_=r'cpf')
            if not isinstance(anchor, Tag):
                continue
            text = anchor.get_text()
            if not (text.startswith('<') and text.endswith('>')):
                continue
            text = include = text[1:-1].strip()
            for prefixes in (context.sources.include_roots, context.sources.strip_includes):
                prefix = next((prefix for prefix in prefixes if include.startswith(prefix)), '')
                include = include[len(prefix) :]
            if not include:
                soup.destroy_node(include_div)
            elif include != text:
                anchor.string = rf'<{include}>'


class SubpageLists(HTMLFixer):
    '''
    Gives a list of links to the subpages of a page the same style as the index pages.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        subpages = context.subpages.get(path.name)
        if not subpages or doc.article is None:
            return
        for ul in soup.find_tags(doc.article, r'ul'):
            if self.__is_subpage_list(ul, subpages):
                soup.add_class(ul, r'm-doc')

    @classmethod
    def __is_subpage_list(cls, ul: Tag, subpages: set) -> bool:
        for li in ul.find_all(r'li', recursive=False):
            if not isinstance(li, Tag):
                continue
            nodes = [node for node in li.contents if str(node).strip()]
            if not nodes or not isinstance(nodes[0], Tag) or nodes[0].get(r'href') not in subpages:
                return False
            for nested in nodes[1:]:
                if not isinstance(nested, Tag) or nested.name != r'ul' or not cls.__is_subpage_list(nested, subpages):
                    return False
        return True


class BlogPosts(HTMLFixer):
    '''
    Adds the date/tag byline to blog post pages, and rewrites the post lists on the blog index and
    tag pages into styled reverse-chronological listings.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        if doc.article_content is None or not context.blog_posts:
            return
        tag_pages = {rf'{blog.tag_page_id(slug)}.html': tag for slug, tag in context.blog_tags.items()}
        post = context.blog_pages.get(path.name)
        if post is not None:
            self.__add_byline(context, doc, post)
        elif path.name == r'blog_tags.html':
            self.__rewrite_tag_index(doc, tag_pages)
        elif path.name == rf'{context.blog.id}.html' or path.name in tag_pages:
            self.__rewrite_index(context, doc)

    @staticmethod
    def __read_list(ul: Tag, pages: dict) -> list[tuple[Tag, Tag, typing.Any]]:
        '''
        Returns the (item, link, value) of each item in a list of links to the given pages.

        pages: file name -> value
        '''
        items = []
        for li in ul.find_all(r'li', recursive=False):
            anchor = li.find(r'a') if isinstance(li, Tag) else None
            value = pages.get(str(anchor.get(r'href'))) if isinstance(anchor, Tag) else None
            if value is None:
                return []
            items.append((li, anchor, value))
        return items

    @classmethod
    def __rewrite_tag_index(cls, doc: soup.HTMLDocument, tag_pages: dict):
        assert doc.article_content is not None
        for ul in soup.find_tags(doc.article_content, r'ul'):
            items = cls.__read_list(ul, tag_pages)
            if not items:
                continue
            soup.set_class(ul, r'poxy-tag-index')
            for _, anchor, tag in items:
                soup.set_class(anchor, r'poxy-tag')
                # the anchor carries the tag page's title, and the index wants the bare tag
                anchor.string = tag[r'display']
                count = len(tag[r'posts'])
                anchor[r'aria-label'] = rf'{tag["display"]}, {count} post{"" if count == 1 else "s"}'
                doc.new_tag(r'span', parent=anchor, string=str(count), class_=r'poxy-tag-count')

    @classmethod
    def __add_byline(cls, context: Context, doc: soup.HTMLDocument, post):
        assert doc.article_content is not None
        h1 = doc.article_content.find(r'h1', recursive=False)
        if not isinstance(h1, Tag):
            return

        meta = doc.new_tag(r'div', class_=r'poxy-post-meta', after=h1)
        doc.new_tag(
            r'time',
            parent=meta,
            string=blog.format_date(post[r'date']),
            class_=r'poxy-post-date',
            datetime=post[r'date'].isoformat(),
        )
        if post[r'draft']:
            doc.new_tag(r'span', parent=meta, string=r'Draft', class_=[r'poxy-tag', r'poxy-tag-draft'])
        if post[r'tags']:
            tags = doc.new_tag(r'span', parent=meta, class_=r'poxy-post-tags')
            for tag in post[r'tags']:
                slug = slugify(tag)
                if context.blog_tags and slug in context.blog_tags:
                    doc.new_tag(
                        r'a', parent=tags, string=tag, class_=r'poxy-tag', href=rf'{blog.tag_page_id(slug)}.html'
                    )
                else:
                    doc.new_tag(r'span', parent=tags, string=tag, class_=r'poxy-tag')

        cls.__add_metadata(doc, post)

    @classmethod
    def __add_metadata(cls, doc: soup.HTMLDocument, post):
        # per-page, so it cannot live in m.css's HTML_HEADER, which is one global string spliced
        # identically into every page
        if doc.head is None:
            return
        tags = [
            (r'property', r'og:type', r'article'),
            (r'property', r'og:title', post[r'title']),
            (r'property', r'article:published_time', post[r'date'].isoformat()),
            (r'name', r'twitter:title', post[r'title']),
        ]
        if post[r'excerpt']:
            tags.append((r'property', r'og:description', post[r'excerpt']))
            tags.append((r'name', r'twitter:description', post[r'excerpt']))
            tags.append((r'name', r'description', post[r'excerpt']))
        if post[r'draft']:
            tags.append((r'name', r'robots', r'noindex'))

        # attrs= rather than kwargs: a bare name= would collide with BeautifulSoup.new_tag's own
        # 'name' parameter, which raises TypeError
        for key_name, key, content in tags:
            # replace poxy's site-wide value rather than emitting a second, conflicting tag
            existing = doc.head.find(r'meta', attrs={key_name: key})
            if isinstance(existing, Tag):
                existing[r'content'] = content
                continue
            doc.new_tag(r'meta', parent=doc.head, attrs={key_name: key, r'content': content})

        # article:tag is legitimately repeated, so it never replaces
        for tag in post[r'tags']:
            doc.new_tag(r'meta', parent=doc.head, attrs={r'property': r'article:tag', r'content': tag})

    @classmethod
    def __rewrite_index(cls, context: Context, doc: soup.HTMLDocument):
        assert doc.article_content is not None
        for ul in soup.find_tags(doc.article_content, r'ul'):
            items = cls.__read_list(ul, context.blog_pages)
            if not items:
                continue
            soup.set_class(ul, r'poxy-blog-index')
            for li, anchor, post in items:
                anchor = anchor.extract()
                li.clear()
                soup.set_class(li, r'poxy-blog-entry')
                soup.set_class(anchor, r'poxy-blog-entry-title')
                doc.new_tag(
                    r'time',
                    parent=li,
                    string=blog.format_date(post[r'date']),
                    class_=r'poxy-blog-entry-date',
                    datetime=post[r'date'].isoformat(),
                )
                li.append(anchor)
                if post[r'excerpt']:
                    doc.new_tag(r'p', parent=li, string=post[r'excerpt'], class_=r'poxy-blog-entry-excerpt')


class Canonical(HTMLFixer):
    '''
    Adds <link rel="canonical"> (and og:url on blog posts) to every page. Per-page, so it cannot go in
    m.css's HTML_HEADER, which is one global string.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        if not context.site_url or doc.head is None:
            return
        url = rf'{context.site_url}/{path.name}'
        if doc.head.find(r'link', attrs={r'rel': r'canonical'}) is not None:
            return
        doc.new_tag(r'link', parent=doc.head, attrs={r'rel': r'canonical', r'href': url})
        if path.name in context.blog_pages:
            doc.new_tag(r'meta', parent=doc.head, attrs={r'property': r'og:url', r'content': url})


class Redirects(HTMLFixer):
    '''
    Adds the script that handles the anchors in the 'redirects' option. A server never sees the anchor of a url.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        prefix = rf'{path.name}#'
        targets = {old[len(prefix) :]: new for old, new in context.redirects.items() if old.startswith(prefix)}
        if targets and doc.head is not None:
            targets = json.dumps(targets).replace(r'<', r'\u003c')
            doc.new_tag(r'script', parent=doc.head, string=rf'redirect_old_anchors({targets});')


class Banner(HTMLFixer):
    '''
    Replaces the title of index.html with the 'banner' option, or with the first image on the page
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        if doc.article_content is None or path.name.lower() != 'index.html':
            return
        parent = doc.article_content

        h1 = parent.find('h1', recursive=False)
        if not isinstance(h1, Tag):
            return
        header = h1
        assert doc.body is not None

        # ensure it's the first image in the page, before any subsections or headings
        banner = parent.find('img', recursive=False)
        if (
            not isinstance(banner, Tag)
            or not banner.get(r'src')
            or banner.find_previous_sibling(['section', 'h2', 'h3', 'h4', 'h5', 'h6']) is not None
        ):
            banner = None
        if context.banner:
            banner = banner or doc.new_tag(r'img', class_=r'm-image', alt=context.name)
            banner[r'src'] = context.banner

        if banner is not None:
            header = banner.extract()
            h1.replace_with(header)
            header[r'id'] = r'poxy-main-banner'
            soup.add_class(doc.body, r'poxy-has-main-banner')
        elif not context.has_main_page_badges:
            return

        if context.badges:
            soup.add_class(doc.body, r'poxy-has-badges')
            span_size = 0
            span_size = 2 if not span_size and (len(context.badges) % 2) == 0 else span_size
            span_size = 3 if not span_size and (len(context.badges) % 3) == 0 else span_size
            span_size = 2 if not span_size else span_size
            idx = 0
            span = None
            parent = doc.new_tag(r'div', id=r'poxy-badges', after=header)
            for alt, src, href in context.badges:
                if span is None or (idx % span_size) == 0:
                    span = doc.new_tag(r'span', parent=parent)
                img_parent = span
                if href:
                    img_parent = doc.new_tag(r'a', parent=span, href=href, target=r'_blank')
                img = doc.new_tag(r'img', parent=img_parent, src=src)
                if alt:
                    img[r'alt'] = alt
                idx += 1


class CodeBlocks(HTMLFixer):
    '''
    Fixes various issues and improves syntax highlighting in <code> blocks.
    '''

    __keywords = (
        r'alignas',
        r'alignof',
        r'bool',
        r'char',
        r'char16_t',
        r'char32_t',
        r'char8_t',
        r'class',
        r'const',
        r'consteval',
        r'constexpr',
        r'constinit',
        r'do',
        r'double',
        r'else',
        r'explicit',
        r'false',
        r'float',
        r'if',
        r'inline',
        r'int',
        r'long',
        r'mutable',
        r'noexcept',
        r'short',
        r'signed',
        r'sizeof',
        r'struct',
        r'template',
        r'true',
        r'typename',
        r'unsigned',
        r'void',
        r'wchar_t',
        r'while',
    )

    __ns_token_expr = re.compile(r'(?:::|[a-zA-Z_][a-zA-Z_0-9]*|::[a-zA-Z_][a-zA-Z_0-9]*|[a-zA-Z_][a-zA-Z_0-9]*::)')
    __ns_full_expr = re.compile(r'(?:::)?[a-zA-Z_][a-zA-Z_0-9]*(::[a-zA-Z_][a-zA-Z_0-9]*)*(?:::)?')
    __compound_starter_classes = (  # must not contain: fm, o, p, nc, mi, nf, nn
        r'n',
        r'no',
        r'nl',
        r'ne',
        r'nx',
        r'kt',
        r'kr',
        r'nb',
    )
    __compound_classes = (*__compound_starter_classes, r'mi', r'nf', r'nc', r'nn')  # must not contain:  fm, o, p
    __func_name = re.compile(r'^\s*[a-zA-Z_][a-zA-Z0-9_]*\s*$')
    __func_bracket = re.compile(r'^\s*[(]')

    @staticmethod
    def __make_recolour() -> typing.Callable[[Tag, str], bool]:
        given = set()

        def recolour(tag: Tag, class_: str) -> bool:
            # the passes over a block come to an end because a tag gets each class at most once
            if (id(tag), class_) in given or soup.get_classes(tag) == [class_]:
                return False
            given.add((id(tag), class_))
            soup.set_class(tag, class_)
            return True

        return recolour

    @classmethod
    def __is_called(cls, tag: Tag) -> bool:
        bracket = tag.next_sibling
        return (
            tag.string is not None
            and cls.__func_name.fullmatch(tag.string) is not None
            and isinstance(bracket, Tag)
            and soup.has_any_classes(bracket, r'p')
            and bracket.string is not None
            and cls.__func_bracket.search(bracket.string) is not None
        )

    @classmethod
    def __colourize_compound_def(cls, tags: list[Tag], context, recolour) -> bool:
        assert tags
        assert tags[0].string != '::'
        assert len(tags) == 1 or tags[-1].string != '::'
        full_str = ''.join([tag.get_text() for tag in tags])
        # these are collected as set[str] then compiled to patterns in-place by the xml stage; by now
        # they are re.Pattern, but the checker only sees the set type
        code_blocks = typing.cast(typing.Any, context.code_blocks)

        def colourize_case(c: str) -> bool:
            changed = recolour(tags.pop(), c)
            while tags and tags[-1].string == r'::':
                del tags[-1]
            if tags:
                changed = cls.__colourize_compound_def(tags, context, recolour) or changed
            return changed

        if code_blocks.enums.fullmatch(full_str):
            return colourize_case(r'mi')  # Literal.Number.Integer

        if code_blocks.functions.fullmatch(full_str):
            return colourize_case(r'nf')  # Name.Function

        if code_blocks.types.fullmatch(full_str):
            return colourize_case(r'nf' if cls.__is_called(tags[-1]) else r'nc')  # Name.Class

        while not code_blocks.namespaces.fullmatch(full_str):
            del tags[-1]
            while tags and tags[-1].string == r'::':
                del tags[-1]
            if not tags:
                return False
            full_str = ''.join([tag.get_text() for tag in tags])

        changed = len(tags) > 1
        while len(tags) > 1:
            tags.pop().decompose()
        tags[0].string = full_str
        return recolour(tags[0], r'nn') or changed  # Name.Namespace

    @classmethod
    def __spans(cls, code_block: Tag, classes) -> list[Tag]:
        return [span for span in soup.find_tags(code_block, r'span', classes) if span.string is not None]

    @staticmethod
    def __next_operator(span: Tag, text: str) -> typing.Optional[Tag]:
        for sibling in span.next_siblings:
            if not isinstance(sibling, Tag) or sibling.name != r'span':
                continue
            if sibling.string == text and soup.has_any_classes(sibling, r'o'):
                return sibling
        return None

    def __highlight(self, context: Context, code_block: Tag, recolour) -> bool:
        '''
        Makes one pass over a code block. Returns true if another one is necessary.
        '''
        changed = False

        # c-style multi-line comments (doxygen butchers them)
        mlc_open = next((s for s in self.__spans(code_block, r'o') if s.string == '/!*'), None)
        while mlc_open is not None:
            mlc_close = self.__next_operator(mlc_open, '*!/')
            if mlc_close is None:
                break
            changed = True
            next_open = self.__next_operator(mlc_close, '/!*')

            tags = []
            current = mlc_open
            while current is not None:
                tags.append(current)
                if current is mlc_close:
                    break
                current = current.next_sibling

            mlc_open.string = '/*'
            mlc_close.string = '*/'
            string = ''
            for tag in tags:
                string = string + tag.get_text()
            mlc_open.string = string
            soup.set_class(mlc_open, 'cm')
            while len(tags) > 1:
                soup.destroy_node(tags.pop())

            mlc_open = next_open

        # macros
        for span in self.__spans(code_block, self.__compound_classes):
            if typing.cast(typing.Any, context.code_blocks).macros.fullmatch(span.get_text()):
                changed = recolour(span, r'fm') or changed  # Name.Function.Magic

        # collect all names and glom them all together as compound names
        spans = self.__spans(code_block, self.__compound_starter_classes)
        compound_names = []
        compound_name_evaluated_tags = set()
        for i in range(0, len(spans)):
            current = spans[i]
            if id(current) in compound_name_evaluated_tags:
                continue

            compound_name_evaluated_tags.add(id(current))
            tags = [current]
            while True:
                prev = current.previous_sibling
                if prev is None or not isinstance(prev, Tag):
                    break
                prev_string = prev.string
                if (
                    prev_string is None
                    or not soup.has_any_classes(prev, *self.__compound_classes, r'o', r'p')
                    or not self.__ns_token_expr.fullmatch(prev_string)
                ):
                    break
                current = prev
                tags.insert(0, current)
                compound_name_evaluated_tags.add(id(current))

            current = spans[i]
            while True:
                nxt = current.next_sibling
                if nxt is None or not isinstance(nxt, Tag):
                    break
                nxt_string = nxt.string
                if (
                    nxt_string is None
                    or not soup.has_any_classes(nxt, *self.__compound_classes, r'o', r'p')
                    or not self.__ns_token_expr.fullmatch(nxt_string)
                ):
                    break
                current = nxt
                tags.append(current)
                compound_name_evaluated_tags.add(id(current))

            full_str = ''.join([tag.get_text() for tag in tags])
            if self.__ns_full_expr.fullmatch(full_str):
                while tags and tags[0].string == '::':
                    del tags[0]
                while tags and tags[-1].string == '::':
                    del tags[-1]
                if tags:
                    compound_names.append(tags)

        # types, namespaces, enums, free functions
        for tags in compound_names:
            changed = self.__colourize_compound_def(tags, context, recolour) or changed

        # functions
        for span in self.__spans(code_block, (r'n', r'nc')):
            if self.__is_called(span):
                changed = recolour(span, r'nf') or changed

        # keywords
        for span in self.__spans(code_block, self.__compound_classes):
            if span.string in self.__keywords:
                changed = recolour(span, r'k') or changed  # Keyword

        return changed

    @staticmethod
    def __split_paragraph(doc: soup.HTMLDocument, paragraph: Tag, code_block: Tag):
        '''
        Moves a code block out of a paragraph. The text after the block goes into a new paragraph.
        '''
        rest = doc.new_tag(r'p', after=paragraph, attrs={k: v for k, v in paragraph.attrs.items() if k != r'id'})
        rest.extend(list(code_block.next_siblings))
        paragraph.insert_after(code_block.extract())
        code_block.name = 'pre'

        for p, index, strip in ((paragraph, -1, str.rstrip), (rest, 0, str.lstrip)):
            edge = p.contents[index] if p.contents else None
            if type(edge) is NavigableString:
                edge.replace_with(NavigableString(strip(edge)))
            if not p.contents or (p.string is not None and not p.string.strip()):
                soup.destroy_node(p)

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        assert doc.body is not None

        # fix up syntax highlighting
        for code_block in soup.find_tags(doc.body, soup.CODE_TAGS, 'm-code'):
            recolour = self.__make_recolour()
            while self.__highlight(context, code_block, recolour):
                code_block.smooth()

        # fix doxygen butchering code blocks as inline nonsense
        for code_block in soup.find_tags(doc.body, 'code', ('m-code', 'm-console')):
            parent = code_block.parent
            if (
                parent is not None
                and parent.name == r'p'
                and parent.parent is not None
                and parent.parent.name in (r'div', r'section')
            ):
                self.__split_paragraph(doc, parent, code_block)


class AutoDocLinks(HTMLFixer):
    '''
    Adds links to additional sources where appropriate.
    '''

    def __init__(self):
        self.__matches_groupless = {}  # the same few strings occur on every page
        self.__with_groups = None

    @staticmethod
    def __non_empty_matches(expr: re.Pattern, text: str) -> typing.Iterator[re.Match]:
        # an empty match consumes no text and would match again forever
        return (m for m in expr.finditer(text) if m[0])

    def __matches(
        self, context: Context, text: str, full=False, first=0
    ) -> typing.Iterator[tuple[int, re.Pattern, str]]:
        '''
        Yields the (index, expression, uri) of each autolink that matches the text, in order.

        first: the index of the first autolink to try
        '''

        def matches(expr: re.Pattern) -> bool:
            if full:
                return bool(text) and expr.fullmatch(text) is not None
            return any(self.__non_empty_matches(expr, text))

        # autolink keys are compiled to patterns by the time this fixer runs
        autolinks = typing.cast(typing.Sequence[tuple[re.Pattern, str]], context.autolinks)
        if self.__with_groups is None:
            self.__with_groups = [i for i, (expr, _) in enumerate(autolinks) if expr.groups]
        if (text, full) not in self.__matches_groupless:
            assert context.any_groupless_autolink is not None
            self.__matches_groupless[text, full] = matches(context.any_groupless_autolink)

        candidates = range(first, len(autolinks))
        if not self.__matches_groupless[text, full]:
            candidates = [i for i in self.__with_groups if i >= first]
        for i in candidates:
            expr, uri = autolinks[i]
            if matches(expr):
                yield i, expr, uri

    @classmethod
    def __add_links(
        cls, doc: soup.HTMLDocument, string: NavigableString, expr: re.Pattern, uri: str
    ) -> list[NavigableString]:
        '''
        Links each match of an expression in a string to the uri. Returns the strings around the links.
        '''
        text = str(string)
        rest = []
        end = 0
        for m in cls.__non_empty_matches(expr, text):
            if m.start() > end:
                rest.append(NavigableString(text[end : m.start()]))
                string.insert_before(rest[-1])
            link = doc.new_tag('a', before=string, string=m[0], class_=['m-doc', 'poxy-injected'], href=uri)
            if uri.startswith('http'):
                soup.add_class(link, 'poxy-external')
                link['target'] = '_blank'
            end = m.end()
        if end < len(text):
            rest.append(NavigableString(text[end:]))
            string.insert_before(rest[-1])
        string.extract()
        return rest

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        if doc.article_content is None:
            return

        # first check all existing doc links to make sure they aren't erroneously linked to the wrong thing
        for link in soup.find_tags(doc.article_content, 'a', 'm-doc'):
            href = link.get('href')
            page = str(href).partition('#')[0]
            if href and page in ('', path.name):  # don't override internal self-links
                continue
            _, _, uri = next(self.__matches(context, link.get_text(), full=True), (None, None, None))
            if uri is None or uri in (href, page):
                continue
            link['href'] = uri
            soup.set_class(link, ['m-doc', 'poxy-injected'])
            if uri.startswith('http'):
                soup.add_class(link, 'poxy-external')

        # now search the document for any other potential links
        pending = [(string, 0) for string in soup.strings_outside(doc.article_content, 'a')]
        while pending:
            string, first = pending.pop()
            for index, expr, uri in self.__matches(context, str(string), first=first):
                if uri == path.name:  # don't create unnecessary self-links
                    continue
                # the text around the new links can still match this autolink and the ones after it
                pending += [(s, index) for s in self.__add_links(doc, string, expr, uri)]
                break


class Links(HTMLFixer):
    '''
    Fixes various minor issues with anchor tags.
    '''

    __external_href = re.compile(r'^(?:https?|s?ftp|mailto)[:].+$', re.I)
    # a leading slash is the root of the website, which can be above the output directory
    __local_href = re.compile(r'^([-_a-zA-Z0-9][-/_a-zA-Z0-9]*\.[a-zA-Z]+)(?:#(.*))?$')
    __godbolt = re.compile(r'^\s*(?:https?[:]//)?(?:www[.])?godbolt[.]org/z/.+?$', re.I)
    __cppreference = re.compile(r'^\s*(?:https?[:]//)?(?:[a-z]+[.])?cppreference[.]com/.*$', re.I)
    __named_req = re.compile(r'^\s*(?:https?[:]//)?(?:[a-z]+[.])?cppreference[.]com/.+?/named_req/.+?$', re.I)

    @staticmethod
    def __own_page(context: Context, href: str, path: Path) -> str:
        """The relative form of a link to a page of site_url. Blank if it is not one."""
        if not context.site_url or not href.startswith(context.site_url):
            return ''
        m = re.fullmatch(r'(?:/([^/?#]*))?(#.*)?', href[len(context.site_url) :])
        if not m:
            return ''
        page = m[1] or r'index.html'
        return page + (m[2] or '') if (path.parent / page).is_file() else ''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        assert doc.body is not None
        body = doc.body

        elems_with_ids = [e for e in body.descendants if isinstance(e, Tag) and e.attrs.get('id')]
        elems_with_ids = {str(e['id']): e for e in elems_with_ids}
        member_anchors = context.old_anchors.get(path.name, {})

        def find_ancestor(start: Tag, predicate) -> typing.Optional[Tag]:
            parent = start.parent
            while parent is not None and parent is not body:
                if isinstance(parent, Tag) and predicate(parent):
                    return parent
                parent = parent.parent
            return None

        for anchor in soup.find_tags(body, 'a'):
            if 'href' not in anchor.attrs:
                continue
            href = str(anchor['href'])

            # a link to the published website has to work in a local build, and stay in the same version
            own_page = self.__own_page(context, href, path)
            if own_page:
                href = own_page
                anchor['href'] = href
                if 'target' in anchor.attrs:
                    del anchor['target']

            # make sure internal links to #ids on the same page don't get treated as external links
            # (some versions of doxygen did this with @ref)
            if href.startswith(rf'{path.name}#'):
                href = href[len(rf'{path.name}') :]
                anchor['href'] = href

            # tag links to cppreference.com
            if self.__cppreference.fullmatch(href):
                soup.add_class(anchor, 'poxy-cppreference')

            # tag links to cpp named requirements
            if self.__named_req.fullmatch(href):
                soup.add_class(anchor, 'poxy-named-requirement')

            # make sure links to external sources are correctly marked as such
            if self.__external_href.fullmatch(href) is not None:
                anchor['target'] = '_blank'
                soup.add_class(anchor, 'poxy-external')

                # do magic with godbolt.org links
                if self.__godbolt.fullmatch(href):
                    soup.add_class(anchor, 'poxy-godbolt')
                    anchor_parent = anchor.parent
                    next_sibling = anchor_parent.next_sibling if anchor_parent is not None else None
                    if (
                        anchor_parent is not None
                        and anchor_parent.name == 'p'
                        and len(anchor_parent.contents) == 1
                        and isinstance(next_sibling, Tag)
                        and next_sibling.name in soup.CODE_TAGS
                    ):
                        soup.add_class(anchor_parent, ('m-note', 'm-success', 'poxy-godbolt'))
                        next_sibling.insert(0, anchor_parent.extract())
                continue

            is_mdoc = r'class' in anchor.attrs and (r'm-doc' in anchor['class'] or r'm-doc-self' in anchor['class'])

            # make sure links to local files point to actual existing files
            match = self.__local_href.fullmatch(href)
            if match and not coerce_path(path.parent, match[1]).exists():
                # non-existent hrefs that correspond to internal documentation can sometimes by fixed by the next step
                if is_mdoc:
                    href = r'#'
                    anchor['href'] = href
                # otherwise this is a href to a non-existent file so we just convert it to a plain span
                else:
                    for attr in (
                        r'download',
                        r'href',
                        r'hreflang',
                        r'media',
                        r'ping',
                        r'referrerpolicy',
                        r'rel',
                        r'target',
                        r'type',
                    ):
                        if attr in anchor.attrs:
                            del anchor[attr]
                    anchor.name = r'span'
                    soup.add_class(anchor, 'poxy-dead-link')
                    continue

            # make sure internal documentation #id links actually have somewhere to go
            if is_mdoc and href.startswith(r'#') and (len(href) == 1 or href[1:] not in elems_with_ids):
                soup.remove_class(anchor, 'm-doc')
                soup.add_class(anchor, 'm-doc-self')
                anchor['href'] = '#'
                parent_with_id = find_ancestor(anchor, lambda t: t.get('id') in member_anchors)
                if parent_with_id is None:
                    parent_with_id = find_ancestor(anchor, lambda t: t.name in (r'dt', r'tr') and not t.has_attr('id'))
                    if parent_with_id is not None:
                        parent_with_id['id'] = sha256(parent_with_id.get_text())
                        elems_with_ids[str(parent_with_id['id'])] = parent_with_id
                if parent_with_id is None:
                    parent_with_id = find_ancestor(anchor, lambda t: t.has_attr('id'))
                if parent_with_id is not None:
                    anchor['href'] = '#' + str(parent_with_id['id'])


class EmptyTags(HTMLFixer):
    '''
    Prunes the tree of various empty tags (happens as a side-effect of some other operations).
    '''

    @staticmethod
    def __has_purpose(tag: Tag) -> bool:
        if tag.find_parent([*soup.CODE_TAGS]) is not None:
            return False
        # an icon font shows an icon in an empty span
        return bool(tag.attrs.keys() - {r'class'}) or not all(
            c.startswith((r'm-', r'poxy-')) for c in soup.get_classes(tag)
        )

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        assert doc.body is not None
        tags = [t for t in soup.find_tags(doc.body, (r'p', r'span')) if not t.contents or t.string == '']
        tags = [t for t in tags if not self.__has_purpose(t)]
        for tag in tags:
            soup.destroy_node(tag)
        if tags:
            doc.smooth()


class FixTOC(HTMLFixer):
    '''
    Fixes minor table-of-contents issues.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):

        if doc.table_of_contents is None:
            return

        # inject css classes
        soup.add_class(doc.table_of_contents, r'poxy-toc')
        doc.table_of_contents['id'] = r'poxy-toc'
        assert doc.body is not None
        soup.add_class(doc.body, r'poxy-has-toc')

        # fix <ul> <li> <a href="#"></a> <ul> <li> </li> </ul> </ul>
        ul_tag = doc.table_of_contents.find("ul", recursive=False)
        items = ul_tag.find_all("li", recursive=False) if isinstance(ul_tag, Tag) else []

        def string_content(tag: Tag) -> str:
            return ''.join([x.strip() for x in tag.contents if isinstance(x, NavigableString)])

        for item in items:
            if not isinstance(item, Tag):
                continue
            if len(item.contents) != 5 or string_content(item) != '':
                continue

            ul = soup.find_tags(item, r'ul')
            if not len(ul) == 1 or id(ul[0].parent) != id(item) or string_content(ul[0]) != '':
                continue
            ul = ul[0]

            li = soup.find_tags(item, r'li')
            if not len(li) == 1 or id(li[0].parent) != id(ul) or string_content(li[0]) != '':
                continue
            li = li[0]
            li_tags = [x for x in li.contents if not isinstance(x, NavigableString)]
            if len(li_tags) != 1:
                continue

            a = soup.find_tags(item, r'a')
            if not len(a) == 2:
                continue
            a0, a1 = a[0], a[1]
            if (
                id(a0.parent) != id(item)
                or id(a1.parent) != id(li)
                or a0['href'] != '#'
                or string_content(a0) != ''
                or a1.get_text().strip() == ''
            ):
                continue

            item.clear()
            item.append(a1)


class RestoreMarkdownSentinels(HTMLFixer):
    '''
    Restores the entity and '@' sentinels that were injected before doxygen ran. The sentinels are
    underscore-free so m.css's add_wbr() leaves them intact.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        assert doc.html is not None
        for node in list(doc.html.descendants):
            if isinstance(node, NavigableString):
                restored = restore_entities(node)
                if restored != node:
                    node.replace_with(type(node)(restored))
            elif isinstance(node, Tag):
                for key, value in node.attrs.items():
                    if isinstance(value, str) and (restored := restore_entities(value)) != value:
                        node[key] = restored


class InjectSVGs(HTMLFixer):
    '''
    Injects the contents of SVG <img> tags directly into the document.
    '''

    __size_in_style = re.compile(r'(?<![-\w])(?:width|height)\s*:', re.I)

    @classmethod
    def __make_scalable(cls, svg: Tag):
        '''
        Replaces the size in an <svg> with a viewBox.
        '''
        size = [svg.attrs.pop(name, None) for name in (r'width', r'height')]
        # without a viewBox, a browser crops the svg and does not scale it
        if r'viewBox' not in svg.attrs:
            numbers = [re.fullmatch(r'\s*([0-9.]+)(?:px)?\s*', str(s)) for s in size]
            if all(numbers):
                svg[r'viewBox'] = rf'0 0 {" ".join(n[1] for n in numbers if n)}'

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        assert doc.body is not None
        count = 0
        for img in soup.find_tags(doc.body, r'img'):
            src = str(img.get(r'src', ''))
            if is_uri(src) or not src.lower().endswith(r'.svg'):
                continue
            file = Path(path.parent, src)
            if not file.is_file() or file.stat().st_size > (1024 * 16):  # max 16 kb
                continue
            svg = SVG(
                file,  #
                logger=context.verbose_logger,
                root_id=str(img[r'id']) if r'id' in img.attrs else rf'poxy-injected-svg-{count}',
                root_classes=(*soup.get_classes(img), r'poxy-injected-svg'),
            )
            attrs = {k: v for k, v in img.attrs.items() if k not in (r'src', r'id', r'class')}
            alt = attrs.pop(r'alt', '')
            injected = soup.replace_tag(img, str(svg))[0]
            if {r'width', r'height'} & attrs.keys() or self.__size_in_style.search(str(attrs.get(r'style', ''))):
                self.__make_scalable(injected)
            injected.attrs.update(attrs)
            if alt:
                injected[r'role'] = r'img'
                injected[r'aria-label'] = alt
            count += 1


class Lightbox(HTMLFixer):
    '''
    Wraps content images in a link to the full-size original. poxy.js intercepts the click and shows
    an overlay; without javascript the link still opens the image.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        if not context.lightbox or doc.article_content is None:
            return

        for img in soup.find_tags(doc.article_content, r'img'):
            src = str(img.get(r'src', '')).strip()
            # an image inside a link has an owner
            if not src or img.find_parent(r'a') is not None:
                continue
            # poxy's own chrome, not content; both are styled by selectors a wrapper would break
            if img.get(r'id') == r'poxy-main-banner' or img.find_parent(attrs={r'id': r'poxy-badges'}) is not None:
                continue
            anchor = doc.new_tag(r'a', class_=r'poxy-lightbox', href=src, before=img)
            anchor.append(img.extract())


class ReturnTypes(HTMLFixer):
    '''
    Fixes various issues with function return types
    '''

    __deduced_auto = re.compile(rf'\)[ \t]*->[ \t]*{DEDUCED_AUTO_RETURN_TYPE}')
    __arrow = re.compile(r'(\)(?:\s+(?:const|volatile|mutable|noexcept|&&?))*)\s+->\s*')
    __qualifiers = re.compile(r'(?:^|\s->\s*)(?:const|volatile|const\s+volatile|volatile\s+const)$')

    @classmethod
    def __needs_space(cls, string: NavigableString) -> bool:
        '''
        Returns true if a string ends in a qualifier that touches the link to the qualified type.
        '''
        link = string.next_sibling
        return (
            isinstance(link, Tag)
            and link.name == r'a'
            and soup.get_classes(link) == [r'm-doc']
            and string.parent is not None
            and soup.has_any_classes(string.parent, r'm-doc-wrap-bumper', r'm-doc-wrap')
            and cls.__qualifiers.search(string) is not None
        )

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        if doc.article_content is None:
            return
        for string in soup.prose_strings(doc.article_content):
            # fix 'auto() -> auto'
            text = self.__deduced_auto.sub(r')', string).replace(DEDUCED_AUTO_RETURN_TYPE, r'auto')
            if self.__needs_space(string):
                text += '\u00a0'
            # turn -> into a right arrow
            text = self.__arrow.sub('\\1\u00a0\u2192\u00a0', text)
            if text != string:
                string.replace_with(NavigableString(text))


class PageFrame(HTMLFixer):
    '''
    Adds the parts of a page that surround the article: the skip link, the sidebar, the text of the search
    button and the names of the landmarks.
    '''

    __search_keys = r'<kbd>Ctrl K</kbd> or <kbd>/</kbd> to search, <kbd>Esc</kbd> to close'

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        assert doc.html is not None
        assert doc.body is not None
        header, main, footer = (doc.body.find(name, recursive=False) for name in (r'header', r'main', r'footer'))
        search = doc.body.find(r'div', id=r'search', recursive=False)

        # poxy.js changes the keyboard shortcuts of m.css
        if isinstance(search, Tag):
            search_keys = search.select_one(r'.m-doc-search-header > div')
            if search_keys is not None:
                search_keys.clear()
                replacement = soup.parse_html(self.__search_keys).body
                assert replacement is not None
                search_keys.extend(list(replacement.contents))

        if context.theme == r'custom':
            return

        # the theme when javascript is disabled
        soup.add_class(doc.html, r'poxy-theme-light' if context.theme == r'light' else r'poxy-theme-dark')

        if isinstance(search, Tag):
            for backdrop in search.select(r':scope > a[href="#!"]:empty'):
                backdrop[r'aria-label'] = r'Close the search'

        if isinstance(footer, Tag) and footer.nav is not None:
            footer.nav[r'aria-label'] = r'Footer'

        if doc.table_of_contents is not None:
            doc.table_of_contents[r'aria-label'] = r'Contents'
            assert doc.table_of_contents.h3 is not None
            doc.table_of_contents.h3[r'aria-level'] = r'2'  # it comes before the first h2

        if isinstance(header, Tag):
            for nav in header.select(r'nav#navigation'):
                nav[r'aria-label'] = r'Main'
            for button in header.select(r'#m-navbar-collapse a.m-doc-search-icon'):
                doc.new_tag(r'span', parent=button, string=r'Search', class_=r'poxy-search-label')
                doc.new_tag(r'kbd', parent=button, string=r'Ctrl K')
            if context.sidebar:
                # filled before the first paint, so that the article does not move
                script = doc.new_tag(r'script', after=header, string=r'install_sidebar();')
                doc.new_tag(r'nav', before=script, id=r'poxy-sidebar', attrs={r'aria-label': r'Site', r'hidden': r''})

        if isinstance(main, Tag):
            for tag in soup.find_tags(main, (r'a', r'iframe')):
                if soup.has_any_classes(tag, r'poxy-iframe-full'):
                    soup.add_class(doc.html, r'poxy-wide')
                elif tag.get(r'onclick') == r'return toggle(this)' and not tag.contents:
                    tag[r'aria-label'] = r'Subpages'
            main[r'id'] = r'poxy-content'
            doc.new_tag(
                r'a',
                parent=doc.body,
                index=0,
                string=r'Skip to content',
                class_=r'poxy-skip-link',
                href=r'#poxy-content',
            )


class RemoveTemplateNoise(HTMLFixer):
    '''
    Removes some template noise from detail blocks.
    '''

    # a '>' that is part of an argument is always in brackets
    __innermost_arguments = re.compile(r'<[^<>()]*>|\([^()]*\)')

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        if doc.article is None:
            return
        for tag in soup.find_tags(doc.article, r'span', r'm-doc-details-prefix'):
            prefix = tag.get_text()
            if '<' not in prefix:
                continue
            replacements = 1
            while replacements:
                prefix, replacements = self.__innermost_arguments.subn('', prefix)
            if re.fullmatch(r'(?:[a-zA-Z_]\w*::)+', prefix):
                tag.string = prefix


class OldAnchors(HTMLFixer):
    '''
    Adds the anchors from doxygen to the members, so links from other websites still work. poxy-page.js replaces them
    in the address bar.
    '''

    def __call__(self, context: Context, doc: soup.HTMLDocument, path: Path):
        old_anchors = context.old_anchors.get(path.name)
        if not old_anchors or doc.article is None:
            return
        for tag in doc.article.find_all(id=lambda id: id in old_anchors):
            assert isinstance(tag, Tag)
            old_anchor = old_anchors[tag[r'id']]
            tag.insert(0, doc.new_tag(r'span', class_=r'poxy-old-anchor', attrs={r'id': old_anchor}))


# =======================================================================================================================
# plain text post-processes
# =======================================================================================================================


class ImplementationDetails(PlainTextFixer):
    '''
    Replaces implementation details with appropriate shorthands.
    '''

    def __call__(self, context: Context, text: str, path: Path) -> str:
        return text.replace(
            r'poxyimplementationdetailimplplaceholder', r'<code class="m-note m-dim poxy-impl">/* ... */</code>'
        )


class MarkdownPages(PlainTextFixer):
    '''
    Cleans up some HTML snafus from markdown-based pages.
    '''

    def __call__(self, context: Context, text: str, path: Path) -> str:
        lower_name = path.name.lower()
        if (
            lower_name.startswith(r'md_')  #
            or lower_name.startswith(r'm_d__')  #
            or (context.changelog and lower_name == r'poxy_changelog.html')
            or (context.main_page and lower_name in (r'poxy_main_page.html', r'index.html'))
        ):
            text = re.sub(r'<p><br[ \t]*/?></p>', r'', text)
        return text


# yapf: disable
BUILTIN_LITERALS = regex_trie(
    *(u + l for u in (r'', r'u', r'U') for l in (r'l', r'L', r'll', r'lL', r'Ll', r'LL')),
    # float, quad
    r'f', r'F', r'q', r'Q',
    # std::chrono
    r'd', r'h', r'min', r'ms', r'ns', r's', r'us', r'y',
    # std::complex
    r'i', r'if', r'il',
    # std::string, std::string_view
    r's', r'sv',
)
# yapf: enable


class Pygments(PlainTextFixer):
    '''
    Fixes minor issues with pygments-generated markup.
    '''

    def __call__(self, context: Context, text: str, path: Path) -> str:
        if r'm-code' not in text:
            return text

        # at some point pygments started adding markup to whitespace,
        # causing an awful lot of markup bloat. m.css does not style this markup
        # so we can safely strip it away.
        text = re.sub(r'<span class="w">(\s+)</span>', r'\1', text)

        # fix numeric UDLs being treated as a separate token
        text = re.sub(
            rf'<span\s+class="(m[bfhio])"\s*>([^<]*?)</span><span class="n">((?:_[a-zA-Z0-9_]*)|{BUILTIN_LITERALS})</span>',  #
            r'<span class="\1">\2\3</span>',
            text,
        )

        # fix string UDLs being treated as a separate token
        text = re.sub(
            rf'<span\s+class="s"\s*>([^<]*?)</span><span class="n">((?:_[a-zA-Z0-9_]*)|{BUILTIN_LITERALS})</span>',  #
            r'<span class="s">\1\2</span>',
            text,
        )

        # hack to make some basic #ifs, #defines etc. look nice
        text = re.sub(
            r'<span\s+class="cp"\s*>(\s*#\s*(?:(?:el)?if(?:n?def)?|define|undef)\s+)([a-zA-Z_][a-zA-Z_0-9]*?)([^a-zA-Z_0-9])',  #
            r'<span class="cp">\1</span><span class="fm">\2</span><span class="cp">\3',
            text,
        )

        # hack to make basic "using XXXX = ..." directives look nice
        text = re.sub(
            r'<span\s+class="k"\s*>(\s*using\s*)</span>(\s+)<span\s+class="n"\s*>([a-zA-Z_][a-zA-Z0-9_]*?)</span>(\s+)<span\s+class="o"\s*>(\s*=\s*)</span>',
            r'<span class="k">\1</span>\2<span class="nc">\3</span>\4<span class="o">\5</span>',
            text,
        )

        return text


class RemoveSearchIndexScript(PlainTextFixer):
    '''
    Removes the element that loads the search index. poxy-page.js loads it after the rest of the page.
    '''

    __script = re.compile(r'<script\b[^>]*\ssrc="searchdata-v2[.]js"[^>]*>\s*</script>')

    def __call__(self, context: Context, text: str, path: Path) -> str:
        before, *after = self.__script.split(text)
        return before.rstrip() + ''.join(after) if after else text


class SectionTitleCodeSpans(PlainTextFixer):
    '''
    Restores inline code spans in section headings. They are encoded as sentinels before m.css runs
    (m.css renders headings as plain text and would otherwise crash on, or truncate, the markup); here
    they are turned back into <code>.
    '''

    __pattern = re.compile(re.escape(SECTION_TITLE_CODE_BEGIN) + r'(.*?)' + re.escape(SECTION_TITLE_CODE_END))

    def __call__(self, context: Context, text: str, path: Path) -> str:
        return self.__pattern.sub(r'<code>\1</code>', text)


def create_all() -> tuple[Union[HTMLFixer, PlainTextFixer], ...]:

    # order matters here! each run of html fixers costs a parse of the page
    return (
        Pygments(),
        SectionTitleCodeSpans(),
        FixTOC(),  # html
        CodeBlocks(),  # html
        Banner(),  # html
        SubpageLists(),  # html, before BlogPosts restyles its lists
        BlogPosts(),  # html
        Canonical(),  # html
        Redirects(),  # html
        StripIncludes(),  # html
        AutoDocLinks(),  # html
        Links(),  # html
        CustomTags(),  # html
        TabBlocks(),  # html
        RemoveTemplateNoise(),  # html
        EmptyTags(),  # html
        RestoreMarkdownSentinels(),  # html
        InjectSVGs(),  # html
        Lightbox(),  # html
        ReturnTypes(),  # html
        OldAnchors(),  # html
        PageFrame(),  # html
        ImplementationDetails(),
        MarkdownPages(),
        RemoveSearchIndexScript(),
    )


__all__ = ['HTMLFixer', 'PlainTextFixer', 'create_all']
