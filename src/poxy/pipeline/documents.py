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


class Document:
    def __init__(self, path: Path, root):
        self.path = path
        self.root = root
        self.changed = False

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
        if doc.changed:
            xml_utils.write(doc.root, doc.path, logger=logger)
            doc.changed = False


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
