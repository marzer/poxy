#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Stable ids: replaces the hashes in the ids from doxygen with names.

In doxygen, the anchor of a member is a hash of the declaration, and the page of a directory is a hash of the
absolute path.
"""

import os

from ..project import Context
from ..utils import *
from .documents import Documents, compounds, location_of

# ids in the page templates of m.css that are also valid C++ names
RESERVED_ANCHORS = frozenset(
    (r'files', r'friends', r'groups', r'namespaces', r'navigation', r'related', r'search', r'signals', r'subdirs')
)

_OPERATORS = {
    r'!': r'not',
    r'!=': r'ne',
    r'%': r'mod',
    r'&': r'bitand',
    r'&&': r'and',
    r'()': r'call',
    r'*': r'star',
    r'+': r'plus',
    r'++': r'increment',
    r',': r'comma',
    r'-': r'minus',
    r'--': r'decrement',
    r'->': r'arrow',
    r'->*': r'arrow-star',
    r'/': r'div',
    r'<': r'lt',
    r'<<': r'shl',
    r'<=': r'le',
    r'<=>': r'spaceship',
    r'=': r'assign',
    r'==': r'eq',
    r'>': r'gt',
    r'>=': r'ge',
    r'>>': r'shr',
    r'[]': r'subscript',
    r'^': r'xor',
    r'|': r'bitor',
    r'||': r'or',
    r'~': r'compl',
}


class _UniqueNames:
    def __init__(self, reserved=()):
        self.__used = set(reserved)
        self.__counts = {}

    def reserve(self, name: str):
        self.__used.add(name)

    def add(self, name: str) -> str:
        """Returns the name, with a number at the end if there is already one like it."""
        unique = name
        count = self.__counts.get(name, 1)
        while unique in self.__used:
            count += 1
            unique = rf'{name}-{count}'
        self.__counts[name] = count
        self.__used.add(unique)
        return unique


def _operator_name(symbol: str):
    if symbol in _OPERATORS:
        return _OPERATORS[symbol]
    if symbol.endswith(r'=') and symbol[:-1] in _OPERATORS:
        return rf'{_OPERATORS[symbol[:-1]]}-assign'
    return None


def make_anchor(name: str, kind: str) -> str:
    operator = re.fullmatch(r'operator([^\w"]+)', name)
    if operator:
        operator_name = _operator_name(re.sub(r'\s+', r'', operator[1]))
        if operator_name:
            return rf'operator-{operator_name}'
    if name.startswith(r'@'):  # anonymous
        return kind
    # an anchor cannot contain _1, because m.css splits an id at the last one
    name = name.replace(r'_1', r'-1')
    return re.sub(r'[^\w~]+', r'-', name).strip(r'-') or kind


def split_member_id(id: str) -> tuple[str, str]:
    """Returns the id of the page, and the anchor."""
    page, _, anchor = id.rpartition(r'_1')
    return (page, anchor)


# the same as in m.css, which uses it for the ids of the sections made by @name
def _slugify_section(name: str) -> str:
    return re.sub(r'[-\s]+', r'-', re.sub(r'[^\w\s-]', r'', name.lower()).strip())


def _overload_order(memberdef):
    location = memberdef.find(r'location')
    attributes = location.attrib if location is not None else {}
    prefix = r'decl' if r'declfile' in attributes else r''
    return (
        memberdef.get(r'prot') == r'private',  # not on the page
        attributes.get(rf'{prefix}file', r''),
        int(attributes.get(rf'{prefix}line') or 0),
        int(attributes.get(rf'{prefix}column') or 0),
        memberdef.findtext(r'argsstring') or r'',
        memberdef.get(r'id'),
    )


def make_member_ids(documents: Documents) -> dict:
    """Returns the stable ids of the members and enum values, keyed on their ids from doxygen."""
    memberdefs = {}
    anchors = {}

    def anchors_of(page: str) -> _UniqueNames:
        return anchors.setdefault(page, _UniqueNames(RESERVED_ANCHORS))

    for doc in documents.values():
        for elem in doc.root.xpath(r'//*[@id]'):
            id = elem.get(r'id')
            if elem.tag == r'memberdef':
                memberdefs.setdefault(id, elem)
            elif elem.tag not in (r'enumvalue', r'compounddef'):
                # the anchor of a section can contain _1
                is_on_page = id.startswith(rf'{doc.id}_1')
                page, anchor = (doc.id, id[len(doc.id) + 2 :]) if is_on_page else split_member_id(id)
                anchors_of(page or doc.id).reserve(anchor)
        for header in doc.root.iterfind(r'compounddef/sectiondef/header'):
            anchors_of(doc.id).reserve(_slugify_section(header.text or r''))

    ids = {}
    for id, memberdef in sorted(memberdefs.items(), key=lambda item: _overload_order(item[1])):
        page, _ = split_member_id(id)
        kind = memberdef.get(r'kind')
        anchor = anchors_of(page).add(make_anchor(memberdef.findtext(r'name') or r'', kind))
        ids[id] = rf'{page}_1{anchor}'
        for value in memberdef.iterfind(r'enumvalue'):
            value_anchor = anchors_of(page).add(rf'{anchor}-{make_anchor(value.findtext("name") or "", "value")}')
            ids[value.get(r'id')] = rf'{page}_1{value_anchor}'
    return ids


def make_directory_ids(context: Context, documents: Documents) -> dict:
    """Returns the stable ids of the directories, keyed on their ids from doxygen."""
    paths = {}
    for doc, compounddef in compounds(documents, r'dir'):
        path = location_of(compounddef) or compounddef.findtext(r'compoundname') or r''
        if os.path.isabs(path):
            try:
                path = os.path.relpath(path, context.input_dir)
            except ValueError:  # a different drive
                pass
        paths[doc.id] = path

    names = _UniqueNames(documents)
    ids = {}
    for id, path in sorted(paths.items(), key=lambda item: (item[1], item[0])):
        # lowercase, because the page is a file and the file system can be case-insensitive
        name = re.sub(r'[^a-z0-9]+', r'_', path.lower()).strip(r'_')
        ids[id] = names.add(rf'dir_{name or "root"}')
    return ids


def old_anchors_by_page(member_ids: dict) -> dict:
    """Returns {page file name: {stable anchor: anchor from doxygen}}."""
    pages = {}
    for old_id, id in member_ids.items():
        page, anchor = split_member_id(id)
        pages.setdefault(rf'{page}.html', {})[anchor] = split_member_id(old_id)[1]
    return pages


def replace_ids(context: Context, documents: Documents, ids: dict):
    if not ids:
        return
    for doc in list(documents.values()):
        for elem in doc.root.xpath(r'//*[@id or @refid]'):
            for attribute in (r'id', r'refid'):
                id = ids.get(elem.get(attribute))
                if id is not None and not elem.get(r'external'):
                    elem.set(attribute, id)
        if doc.id in ids:
            delete_file(doc.path, logger=context.verbose_logger)
            del documents[doc.id]
            doc.path = doc.path.with_stem(ids[doc.id])
            documents[doc.id] = doc


def replace_tagfile_anchors(tagfile_root, ids: dict):
    def find_anchor(page_file, anchor):
        id = ids.get(rf'{(page_file or "").rpartition(".")[0]}_1{anchor}')
        return split_member_id(id)[1] if id else anchor

    for member in tagfile_root.iter(r'member'):
        anchor = member.find(r'anchor')
        if anchor is not None:
            anchor.text = find_anchor(member.findtext(r'anchorfile'), anchor.text)
    for value in tagfile_root.iter(r'enumvalue'):
        if value.get(r'anchor'):
            value.set(r'anchor', find_anchor(value.get(r'file'), value.get(r'anchor')))


__all__ = [
    'RESERVED_ANCHORS',
    'make_anchor',
    'make_directory_ids',
    'make_member_ids',
    'old_anchors_by_page',
    'replace_ids',
    'replace_tagfile_anchors',
    'split_member_id',
]
