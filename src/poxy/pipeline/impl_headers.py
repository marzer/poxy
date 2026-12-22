#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Implementation headers: merges the compounds of 'detail' headers into those of the public headers that include
them, so the documentation reads as if the definitions had always lived in the public header.
"""

import typing

from lxml import etree

from .. import xml_utils
from ..project import Context
from ..utils import *
from ..xml_utils import require
from .documents import Documents, compounds, delete_document, location_of


class ImplementationHeader(typing.NamedTuple):
    path: str
    id: str


class PublicHeader(typing.NamedTuple):
    path: str
    id: str
    impls: list[ImplementationHeader]


def resolve_implementation_headers(configured, file_id_by_location: dict) -> list[PublicHeader]:
    """
    Resolve the configured implementation_headers against doxygen's real file compounds.

    `configured` is the list of (header_path, [impl_pattern, ...]) from the project config; `file_id_by_location`
    maps each documented file's <location> to its doxygen compound id. Each header/impl path is matched by
    location (impl patterns may contain '*' wildcards), and resolved to that compound's actual id.

    This is robust regardless of directory layout: doxygen's file-compound ids depend on STRIP_FROM_PATH
    (basename in some layouts, path-qualified in others), but <location> is always the relative source path.

    Returns each public header that matched at least one implementation file. Raises Error if an implementation
    file is assigned to more than one public header.
    """

    def match_locations(pattern: str) -> list:
        if pattern.find(r'*') == -1:
            return [pattern] if pattern in file_id_by_location else []
        rx = re.sub(r'[*][*]+', r'*', pattern)
        rx = rx.replace(r'*', '\x00')
        rx = re.escape(rx)
        rx = rx.replace('\x00', r'''[^<>:"'|?*\^]*''')
        return sorted(loc for loc in file_id_by_location if re.fullmatch(rx, loc))

    headers = []
    impl_owner = dict()  # impl location -> owning header path (to detect conflicting assignments)
    for header_path, impl_patterns in configured:
        header_id = file_id_by_location.get(header_path)
        if header_id is None:
            continue
        impls = []
        seen = set()
        for pattern in impl_patterns:
            for loc in match_locations(pattern):
                if loc == header_path or loc in seen:
                    continue
                if impl_owner.get(loc, header_path) != header_path:
                    raise Error(
                        rf"implementation_headers: '{loc}' is assigned to both "
                        rf"'{impl_owner[loc]}' and '{header_path}'"
                    )
                seen.add(loc)
                impl_owner[loc] = header_path
                impls.append(ImplementationHeader(loc, file_id_by_location[loc]))
        if impls:
            headers.append(PublicHeader(header_path, header_id, sorted(impls)))
    return headers


def find_implementation_headers(context: Context, documents: Documents) -> list[PublicHeader]:
    if not context.implementation_headers:
        return []

    file_id_by_location = {}
    for doc, compounddef in compounds(documents, r'file'):
        location = location_of(compounddef)
        if location:
            file_id_by_location[location] = doc.id

    headers = resolve_implementation_headers(context.implementation_headers, file_id_by_location)
    context.verbose_value(r'implementation headers', headers)

    resolved = {header.path for header in headers}
    for path, _ in context.implementation_headers:
        if path not in resolved:
            context.warning(rf"implementation_headers: nothing matched for '{path}'")
    return headers


def fold_implementation_header_index_entries(index_root, public_id_by_impl_id: dict) -> bool:
    """
    Fold each implementation header's <doxygenindex> entry into its public header's entry: move the impl
    header's <member>s onto the public header's <compound> and drop the impl entry, so the index reads as if
    the definitions had always lived in the public header (no dangling file compound in the "Files" list).

    `public_id_by_impl_id` maps an implementation-header compound id to its public-header compound id.
    """
    changed = False
    compounds_by_id = {c.get(r'refid'): c for c in index_root.findall(r'compound')}
    for compound in list(index_root.findall(r'compound')):
        hid = public_id_by_impl_id.get(compound.get(r'refid'))
        if hid is None:
            continue
        target = compounds_by_id.get(hid)
        if target is not None:
            for member in compound.findall(r'member'):
                compound.remove(member)
                target.append(member)
        index_root.remove(compound)
        changed = True
    return changed


def extract_implementation_nodes(documents: Documents, headers: list[PublicHeader]) -> dict:
    """
    Remove the <innernamespace>s and <sectiondef>s from each implementation header, and return them
    as {id: [element, ...]}. Headers that have none are omitted.
    """
    impl_ids = {impl.id for header in headers for impl in header.impls}
    extracted = {}
    for doc, compounddef in compounds(documents, r'file'):
        if doc.id not in impl_ids:
            continue
        nodes = compounddef.findall(r'innernamespace') + compounddef.findall(r'sectiondef')
        for node in nodes:
            compounddef.remove(node)
        if nodes:
            extracted[doc.id] = nodes
    return extracted


def merge_implementation_nodes(context: Context, documents: Documents, headers: list[PublicHeader], extracted: dict):
    """Add the nodes from extract_implementation_nodes() to the public headers."""
    for header in headers:
        doc = documents[header.id]
        context.verbose(rf'Merging implementation nodes into {doc.path}')
        compounddef = require(doc.compounddef)
        impl_ids = {impl.id for impl in header.impls}
        nodes = [node for id, impl_nodes in extracted.items() if id in impl_ids for node in impl_nodes]
        merged = False

        namespace_ids = {n.get(r'refid') for n in compounddef.findall(r'innernamespace')}
        for node in nodes:
            if node.tag != r'innernamespace' or node.get(r'refid') in namespace_ids:
                continue
            compounddef.append(node)
            namespace_ids.add(node.get(r'refid'))
            merged = True

        sections = {}
        for section in compounddef.findall(r'sectiondef'):
            sections.setdefault(section.get(r'kind'), section)
        for node in nodes:
            if node.tag != r'sectiondef':
                continue
            section = sections.get(node.get(r'kind'))
            if section is None:
                compounddef.append(node)
                sections[node.get(r'kind')] = node
                merged = True
                continue
            member_ids = {m.get(r'id') for m in section.findall(r'memberdef')}
            for memberdef in node.findall(r'memberdef'):
                if memberdef.get(r'id') not in member_ids:
                    section.append(memberdef)
                    member_ids.add(memberdef.get(r'id'))
                    merged = True

        if merged:
            doc.changed = True
        else:
            context.warning(rf"implementation_header: nothing extracted for '{header.path}'")

    for header in headers:
        for impl in header.impls:
            if impl.id not in extracted:
                context.warning(rf"implementation_header: nothing extracted from '{impl.path}' for '{header.path}'")


def delete_implementation_headers(context: Context, documents: Documents, headers: list[PublicHeader]):
    impl_ids = {impl.id for header in headers for impl in header.impls}
    for id in impl_ids:
        delete_document(documents, id, logger=context.verbose_logger)
    for doc, compounddef in compounds(documents, r'dir'):
        for innerfile in compounddef.findall(r'innerfile'):
            if innerfile.get(r'refid') in impl_ids:
                compounddef.remove(innerfile)
                doc.changed = True


def relink_implementation_header_refs(xml_text: str, iid: str, hid: str, impl_path: str, header_path: str) -> str:
    """
    Re-home a merged-away implementation header onto its public header within one XML file's text.

    When an implementation header's compound (id `iid`, path `impl_path`) is merged into the public header
    (`hid`, `header_path`) and then deleted, the result should read as if the definitions had always lived in
    the public header - no reference to the old compound may survive. We rewrite:
      - <compoundref>/<refid> that point at the old file compound,
      - file-scoped member <id>s and every <refid> to them (these are prefixed with the old compound id; the
        leading quote anchors the match to the start of an id value so a longer compound id that merely shares
        the prefix is never corrupted),
      - the source path.

    The <doxygenindex>'s own `<compound kind="file" refid="{iid}">` entries are NOT relinked here (that would
    duplicate the public header in the file list); they are folded into the public header's entry beforehand by
    fold_implementation_header_index_entries.
    """
    if iid in xml_text:
        xml_text = xml_text.replace(rf'compoundref="{iid}"', rf'compoundref="{hid}"')
        xml_text = xml_text.replace(rf'refid="{iid}"', rf'refid="{hid}"')
        xml_text = xml_text.replace(rf'"{iid}_1', rf'"{hid}_1')
    if impl_path in xml_text:
        # a longer path that contains impl_path is a different file
        path = rf'(?<![\w./\\-]){re.escape(impl_path)}(?![\w-]|\.\w)'
        xml_text = re.sub(path, lambda _: header_path, xml_text)
    return xml_text


def relink_implementation_headers(context: Context, documents: Documents, headers: list[PublicHeader]):
    for doc in documents.values():
        text = original = etree.tostring(doc.root, encoding=r'unicode')
        for header in headers:
            for impl in header.impls:
                text = relink_implementation_header_refs(text, impl.id, header.id, impl.path, header.path)
        if text != original:
            context.verbose(rf"Re-linked implementation headers in '{doc.path}'")
            doc.root = xml_utils.read(text)
            doc.changed = True


def fold_implementation_headers_in_tagfile(tagfile_root, headers: list[PublicHeader]) -> bool:
    """
    Apply the implementation-header merge to the doxygen tagfile so it, too, reads as if the definitions had
    always lived in the public header (otherwise a downstream project consuming the tagfile gets broken links
    to the merged-away implementation pages). For each impl header we:
      - fold its <compound kind="file"> into the public header's (moving members/classes/namespaces, de-duping
        the class/namespace cross-refs) and drop the impl entry,
      - drop now-meaningless <includes> of the merged-away headers,
      - remap page references (<filename>/<anchorfile>) from the impl page to the public page.
    """
    changed = False
    page_remap = {rf'{impl.id}.html': rf'{header.id}.html' for header in headers for impl in header.impls}
    impl_ids = {impl.id for header in headers for impl in header.impls}

    file_compounds = {}
    for compound in tagfile_root.findall(r'compound'):
        if compound.get(r'kind') != r'file':
            continue
        fn = compound.find(r'filename')
        if fn is not None and fn.text:
            file_compounds[fn.text] = compound

    movable = (r'member', r'class', r'namespace', r'concept')
    for header in headers:
        target = file_compounds.get(rf'{header.id}.html')
        for impl in header.impls:
            src = file_compounds.get(rf'{impl.id}.html')
            if src is None:
                continue
            if target is not None:
                existing = {(c.tag, c.text) for c in target}
                for child in list(src):
                    if child.tag not in movable:
                        continue
                    if child.tag != r'member' and (child.tag, child.text) in existing:
                        continue  # de-dupe class/namespace cross-refs
                    src.remove(child)
                    target.append(child)
                    existing.add((child.tag, child.text))
            tagfile_root.remove(src)
            changed = True

    for compound in tagfile_root.findall(r'compound'):
        for inc in list(compound.findall(r'includes')):
            if inc.get(r'id') in impl_ids:
                compound.remove(inc)
                changed = True

    for elem in tagfile_root.iter():
        if elem.tag in (r'filename', r'anchorfile') and elem.text in page_remap:
            elem.text = page_remap[elem.text]
            changed = True

    return changed
