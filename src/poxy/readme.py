#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Functions for using markdown that was written for the website of the repository (e.g. a README) as a page.
"""

import re
import typing

from .mdfilter import LINK_DEFINITION, normalize_link_label, sub_outside_code


class Image(typing.NamedTuple):
    alt: str
    src: str
    href: str


class Header(typing.NamedTuple):
    """The title, banner and badges at the top of a page, and the text after them."""

    title: str  # '' if there is none, or if it is an image
    banner: typing.Optional[Image]
    badges: tuple
    body: str


def _destination(name: str) -> str:
    return rf'(?:\(\s*<?(?P<{name}>[^\s()<>]+)>?(?:\s+"[^"]*")?\s*\)|\[(?P<{name}_label>[^\]]*)\])'


_IMAGE = re.compile(rf'\s*(?P<open>\[)?!\[(?P<alt>[^\]]*)\]{_destination("src")}(?(open)\]{_destination("href")})\s*')
_ATX_TITLE = re.compile(r' {0,3}#[ \t]+(?P<text>[^\n]+?)(?:[ \t]+#+)?[ \t]*(?:\n|$)')
_SETEXT_TITLE = re.compile(r'(?P<text>(?:[ \t]*\S[^\n]*\n)+?) {0,3}=+[ \t]*(?:\n|$)')
_PARAGRAPH = re.compile(r'(?P<text>(?:[ \t]*\S[^\n]*(?:\n|$))+)')
_BADGE_URI = re.compile(r'badge|shields\.io', re.I)
_IMAGE_EXTENSION = r'\.(?i:png|jpe?g|gif|svg|webp|avif|bmp|ico)'
# a path cannot begin with the '#' of an anchor, the '/' of a website root or the scheme of a uri
_RELATIVE_LINK = re.compile(
    r'(?m)(?P<image>!\[(?:[^\[\]\\]|\\.|\[[^\[\]]*\])*\]\([^()\n]*\))'
    r'|(?P<start>(?<!\\)\]\(\s*<?|^ {0,3}\[[^\]\n]+\]:[ \t]*<?'
    rf'(?!\S+{_IMAGE_EXTENSION}\b))(?![#/]|[a-zA-Z][a-zA-Z0-9+.-]*:)(?P<path>[^\s()<>#?]+)(?P<suffix>[^\s()<>]*)'
)


def _read_images(text: str, definitions: dict) -> list:
    """The images in some text. Empty if there is anything else in the text."""

    def uri(m, name: str) -> str:
        return m[name] or definitions.get(normalize_link_label(m[rf'{name}_label'] or m[r'alt']), '')

    images = []
    pos = 0
    while pos < len(text):
        m = _IMAGE.match(text, pos)
        src = uri(m, r'src') if m else ''
        if not m or not src:
            return []
        images.append(Image(m[r'alt'], src, uri(m, r'href') if m[r'open'] else ''))
        pos = m.end()
    return images


def read_header(text: str) -> typing.Optional[Header]:
    """Returns None if there are no images at the top of the page."""
    definitions = {}
    for m in LINK_DEFINITION.finditer(text):
        definitions.setdefault(normalize_link_label(m[r'label']), m[r'uri'])

    title = ''
    images = []
    body = text.lstrip('\n')
    while body:
        heading = _ATX_TITLE.match(body) or _SETEXT_TITLE.match(body)
        block = heading or _PARAGRAPH.match(body)
        block_images = _read_images(block[r'text'], definitions) if block else []
        if not block or not (block_images or (heading and not title)):
            break
        if not block_images:
            title = ' '.join(block[r'text'].split())
        images += block_images
        body = body[block.end() :].lstrip('\n')
    if not images:
        return None
    banner = None if _BADGE_URI.search(images[0].src) else images[0]
    return Header(title, banner, tuple(images[1:] if banner else images), body)


def sub_relative_links(repl: typing.Callable[[str, str], typing.Optional[str]], text: str) -> str:
    """Calls repl with the path, and the query and anchor, of each link to a file. None means no change."""

    def sub(m) -> str:
        uri = None if m[r'image'] else repl(m[r'path'], m[r'suffix'])
        return m[0] if uri is None else m[r'start'] + uri

    return sub_outside_code(_RELATIVE_LINK, sub, text)
