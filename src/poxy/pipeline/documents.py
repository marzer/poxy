#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
The XML files from doxygen as in-memory documents. The preprocessing passes share them, and each file is parsed
and written once.
"""

import typing

from .. import xml_utils
from ..utils import *
from ..xml_utils import is_blank


class Document:
    def __init__(self, path: Path, root):
        self.path = path
        self.root = root

    @property
    def id(self) -> str:
        return self.path.stem

    @property
    def compounddef(self):
        """The <compounddef>, or None if the file has no compound (e.g. index.xml)."""
        return self.root.find(r'compounddef') if self.root.tag == r'doxygen' else None


# keyed on compound id
Documents = dict[str, Document]


def load_documents(dir) -> Documents:
    files = [f for f in get_all_files(dir, any=r'*.xml') if f.name.lower() != r'doxyfile.xml']
    return {f.stem: Document(f, xml_utils.read(f)) for f in files}


def save_documents(documents: Documents, logger=None):
    for doc in documents.values():
        indent(doc.root)
        xml_utils.write(doc.root, doc.path, logger=logger)


# whitespace between the children of these is part of the text
_TEXT_ELEMENTS = frozenset(
    (
        r'caption',
        r'defval',
        r'exceptions',
        r'heading',
        r'initializer',
        r'para',
        r'parametername',
        r'parametertype',
        r'programlisting',
        r'requiresclause',
        r'summary',
        r'term',
        r'title',
        r'type',
        r'typeconstraint',
    )
)

# the children of a text element that are never on the same line as its text
_BLOCK_ELEMENTS = frozenset(
    (
        r'blockquote',
        r'details',
        r'internal',
        r'itemizedlist',
        r'orderedlist',
        r'parameterlist',
        r'parblock',
        r'simplesect',
        r'table',
        r'variablelist',
        r'xrefsect',
    )
)


def _indent_children(elem, newline: str):
    children = blocks = list(elem)
    if elem.tag in _TEXT_ELEMENTS:
        blocks = [child for child in children if child.tag in _BLOCK_ELEMENTS]
    if not blocks:
        return
    child_newline = newline + '\t'
    if blocks[0] is children[0] and is_blank(elem.text):
        elem.text = child_newline
    for child in blocks:
        if len(child):
            _indent_children(child, child_newline)
        if is_blank(child.tail):
            child.tail = child_newline if child is not children[-1] else newline


def indent(root):
    """Indent the elements of a document, but keep the whitespace that is part of a text."""
    for description in root.iter(r'briefdescription', r'detaileddescription', r'inbodydescription'):
        if description.text and description.text.isspace() and not len(description):
            description.text = r''
    for listing in root.iter(r'programlisting'):
        for codeline in listing:
            if is_blank(codeline.tail):
                codeline.tail = None
    _indent_children(root, '\n')


def delete_document(documents: Documents, id: str, logger=None):
    delete_file(documents.pop(id).path, logger=logger)


def compounds(documents: Documents, *kinds: str) -> typing.Iterator[tuple[Document, typing.Any]]:
    """Yields (document, <compounddef>) for each compound of the given kinds. No kinds means every compound."""
    for doc in documents.values():
        compounddef = doc.compounddef
        if compounddef is not None and (not kinds or compounddef.get(r'kind') in kinds):
            yield (doc, compounddef)


def name_of(compounddef) -> str:
    return (compounddef.findtext(r'compoundname') or r'').strip()


def location_of(compounddef) -> typing.Optional[str]:
    """Returns the path of the source file that contains the compound."""
    location = compounddef.find(r'location')
    return location.get(r'file') if location is not None else None


__all__ = [
    'Document',
    'Documents',
    'compounds',
    'delete_document',
    'load_documents',
    'location_of',
    'name_of',
    'save_documents',
]
