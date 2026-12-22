#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Functions and classes for working with SVG files.
"""

from collections.abc import Sequence
from typing import Optional, Union

from lxml import etree

from . import xml_utils
from .utils import *

RX_URL_REFERENCE = re.compile(r'''(url\s*\(\s*["']?\s*#)''', flags=re.I)


def _prefix_ids(root, prefix: str):
    """Adds a prefix to every id in the document, and to the references to them."""
    ids = r'|'.join(re.escape(elem.get(r'id')) for elem in root.iter(r'*') if elem.get(r'id'))
    # a selector is followed by '{', unlike a colour with the same characters
    selector = re.compile(rf'#(?=(?:{ids})(?![\w-])[^{{}}]*\{{)') if ids else None
    for elem in root.iter(r'*'):
        for name, value in elem.attrib.items():
            if name == r'id':
                elem.set(name, rf'{prefix}-{value}')
            elif name in (r'href', r'{http://www.w3.org/1999/xlink}href') and value.strip().startswith(r'#'):
                elem.set(name, rf'#{prefix}-{value.strip()[1:]}')
            else:
                elem.set(name, RX_URL_REFERENCE.sub(rf'\g<1>{prefix}-', value))
        if elem.text and etree.QName(elem).localname == r'style':
            elem.text = RX_URL_REFERENCE.sub(rf'\g<1>{prefix}-', elem.text)
            if selector:
                elem.text = selector.sub(rf'#{prefix}-', elem.text)


class SVG:
    def __init__(
        self,  #
        file_path: Union[Path, str],
        logger=None,
        root_id: Optional[str] = None,
        id_namespace: Optional[str] = None,
        root_classes: Optional[Union[str, Sequence[str]]] = None,
    ):
        # read file
        svg = read_all_text_from_file(file_path, logger=logger)

        # add a namespace prefix to the #ids if requested
        # (so they're unique when injected into HTML etc)
        if root_id is not None:
            root_id = str(root_id).strip()
        if id_namespace is not None:
            id_namespace = str(id_namespace).strip()
        if root_id and id_namespace is None:
            id_namespace = root_id

        # parse into XML
        self.__xml = xml_utils.read(svg, parser=xml_utils.create_parser(remove_blank_text=True))
        if id_namespace:
            _prefix_ids(self.__xml, id_namespace)
        attrs = self.__xml.attrib

        # set/normalize various attributes
        if None not in self.__xml.nsmap:
            attrs[r'xmlns'] = r'http://www.w3.org/2000/svg'
        # if r'xmlns:xlink' not in attrs:
        # 	attrs[r'xmlns:xlink'] = r'http://www.w3.org/1999/xlink')
        if r'version' not in attrs:
            attrs[r'version'] = r'1.1'
        if root_id:
            attrs[r'id'] = root_id

        # some editors use the root attribute to store a bunch of metadata
        # and tracking garbage so delete it
        if r'content' in attrs:
            del attrs[r'content']

        # set class attribute if specified
        if root_classes is not None:
            classes = typing.cast(typing.List[str], list(coerce_collection(root_classes)))
            if classes:
                attrs[r'class'] = r' '.join(classes)
            elif r'class' in attrs:
                del attrs[r'class']

    def __str__(self) -> str:
        return etree.tostring(self.__xml, encoding=r'unicode', xml_declaration=False, pretty_print=False)


__all__ = ['SVG']
