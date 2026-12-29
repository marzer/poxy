#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
XML utilities - Helpers for working with XML using lxml.
"""

import typing
from typing import Union

from lxml import etree

from .utils import *

_T = typing.TypeVar('_T')


def require(value: typing.Optional[_T]) -> _T:
    '''narrows an Optional to non-None at a site where presence is a known invariant (e.g. a child
    element doxygen always emits). makes the man-in-the-middle assumption explicit instead of silent.'''
    assert value is not None
    return value


def create_parser(remove_blank_text=False, **kwargs) -> etree.XMLParser:
    return etree.XMLParser(
        encoding=r'utf-8',  #
        remove_blank_text=remove_blank_text,
        recover=True,
        remove_comments=True,
        remove_pis=True,
        ns_clean=True,
        **kwargs,
    )


DEFAULT_PARSER = create_parser()


def is_blank(text: typing.Optional[str]) -> bool:
    return not text or text.isspace()


def make_child(parent, tag_name: str, **attrs):
    assert parent is not None
    assert tag_name is not None
    assert tag_name
    return etree.SubElement(parent, tag_name, attrib=attrs)


def read(source: Union[str, bytes, Path], parser=None, logger=None):
    assert source is not None
    assert source
    assert isinstance(source, (str, bytes, Path))

    if parser is None:
        parser = DEFAULT_PARSER

    if isinstance(source, Path):
        source = read_all_text_from_file(source, logger=logger)
    if isinstance(source, str):
        source = source.encode(r'utf-8')
    return etree.fromstring(source, parser=parser)


ElementTypes = Union[etree.ElementBase, etree._Element, etree._ElementTree]


def write(
    source: Union[str, bytes, ElementTypes],
    dest: Path,
    parser=None,
    logger=None,
    pretty_print=False,
    xml_declaration=True,
):
    assert source is not None
    assert isinstance(source, (str, bytes, etree.ElementBase, etree._Element, etree._ElementTree))
    assert dest is not None
    assert dest
    dest = coerce_path(dest)

    if isinstance(source, (str, bytes)):
        source = read(source, parser=parser, logger=logger)
    if isinstance(source, etree._ElementTree):
        source = source.getroot()
    assert isinstance(source, etree._Element)

    tree = etree.ElementTree(source)
    tree.write(str(dest), encoding=r'utf-8', xml_declaration=xml_declaration, pretty_print=pretty_print)  #


__all__ = ['create_parser', 'DEFAULT_PARSER', 'is_blank', 'make_child', 'read', 'ElementTypes', 'write', 'require']
