#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
The Doxygen-XML preprocessing stage of the poxy pipeline.

This is poxy's "man-in-the-middle" layer: it rewrites Doxygen's XML to iron out the quirks and
version-to-version differences before m.css ever sees it.
"""

import copy
import typing

from lxml import etree

from .. import doxygen, xml_utils
from ..defaults import CPPREFERENCE_CONCEPTS, Defaults
from ..project import Context
from ..utils import *
from ..xml_utils import require
from . import fixups
from .documents import *
from .impl_headers import (
    PublicHeader,
    delete_implementation_headers,
    extract_implementation_nodes,
    find_implementation_headers,
    fold_implementation_header_index_entries,
    fold_implementation_headers_in_tagfile,
    merge_implementation_nodes,
    relink_implementation_headers,
)
from .stable_ids import make_directory_ids, make_member_ids, old_anchors_by_page, replace_ids, replace_tagfile_anchors


def collect_namespace_member_keys(documents: Documents) -> set:
    """
    Build the set of (anchorfile, anchor) keys for every member that the project's XML attributes to a
    namespace. Doxygen member ids are '<compound-base>_1<anchor>', and the tagfile addresses the same
    member as anchorfile='<compound-base>.html' + anchor='<anchor>', so the two line up exactly.
    Used to strip namespace members that older doxygen duplicates into file compounds even when it emits
    no namespace compound in the tagfile for them to be de-duplicated against.
    """
    keys = set()
    for _, compounddef in compounds(documents, r'namespace'):
        for memberdef in compounddef.iter(r'memberdef'):
            base, separator, anchor = (memberdef.get(r'id') or r'').rpartition(r'_1')
            if separator:
                keys.add((base + r'.html', anchor))
    return keys


def normalize_tagfile(tagfile_root, extra_namespace_member_keys=None) -> bool:
    """
    Normalise a doxygen tagfile for version-independence:
      - drop <compound kind="dir"> entries (directory cross-refs that some doxygen versions emit and
        others don't; they are noise to a tagfile consumer)
      - strip namespace members that older doxygen (<=1.9.x) also duplicates into the owning file
        compound; modern doxygen lists them only in the namespace compound (the file keeps its #defines
        plus a <namespace> backref). every member stays tag-linkable via the namespace compound.
        extra_namespace_member_keys covers members whose namespace doxygen omits from the tagfile
        entirely (e.g. an undocumented namespace), so the tagfile alone can't tell they're namespace-scoped.
      - sort each compound's inner namespace/class/concept refs by name, since doxygen's ordering of
        these is version-dependent
      - drop the synthetic 'md_*' <docanchor> some doxygen versions add to a page generated from a
        markdown file; its id embeds the source path with version-dependent mangling
      - drop <subpage> entries, which only exist from doxygen 1.9.8 onwards and which no tagfile
        consumer reads
    """
    changed = False
    # capture the closing whitespace (the last child's tail sits before </tagfile>) so we can restore it
    # after removing trailing dir compounds, otherwise the previous compound's inter-element tail leaks out
    children = list(tagfile_root)
    closing_tail = children[-1].tail if children else None
    for compound in list(tagfile_root.findall(r'compound')):
        if compound.get(r'kind') == r'dir':
            tagfile_root.remove(compound)
            changed = True
    if changed:
        remaining = list(tagfile_root)
        if remaining and closing_tail is not None:
            remaining[-1].tail = closing_tail

    # de-duplicate namespace members out of file compounds (keyed on (anchorfile, anchor), which a
    # genuinely file-scoped #define never shares with a namespace member)
    namespace_member_keys = set(extra_namespace_member_keys) if extra_namespace_member_keys else set()
    for compound in tagfile_root.findall(r'compound'):
        if compound.get(r'kind') != r'namespace':
            continue
        for member in compound.findall(r'member'):
            anchor = member.findtext(r'anchor')
            if anchor:
                namespace_member_keys.add((member.findtext(r'anchorfile'), anchor))
    if namespace_member_keys:
        for compound in tagfile_root.findall(r'compound'):
            if compound.get(r'kind') != r'file':
                continue
            kids = list(compound)
            compound_tail = kids[-1].tail if kids else None
            removed = False
            for member in compound.findall(r'member'):
                if (member.findtext(r'anchorfile'), member.findtext(r'anchor')) in namespace_member_keys:
                    compound.remove(member)
                    removed = True
            if removed:
                changed = True
                kids = list(compound)
                if kids and compound_tail is not None:
                    kids[-1].tail = compound_tail
    for compound in tagfile_root.findall(r'compound'):
        kids = list(compound)
        compound_tail = kids[-1].tail if kids else None
        removed = False
        for docanchor in compound.findall(r'docanchor'):
            if docanchor.text and docanchor.text.startswith(r'md_'):
                compound.remove(docanchor)
                removed = True
        for subpage in compound.findall(r'subpage'):
            compound.remove(subpage)
            removed = True
        if removed:
            changed = True
            kids = list(compound)
            if kids and compound_tail is not None:
                kids[-1].tail = compound_tail
    for compound in tagfile_root.findall(r'compound'):
        for tag_name in (r'namespace', r'class', r'concept'):
            refs = compound.findall(tag_name)
            if len(refs) < 2:
                continue
            ordered = sorted(refs, key=lambda e: e.text or r'')
            if ordered == refs:
                continue
            idx = list(compound).index(refs[0])
            for r in refs:
                compound.remove(r)
            for i, r in enumerate(ordered):
                compound.insert(idx + i, r)
            changed = True
    return changed


# container kinds m.css prunes when they lack their own brief/detailed (orphaning documented children)
_SURVIVOR_COMPOUND_KINDS = frozenset((r'namespace', r'class', r'struct', r'union', r'file', r'concept'))

# inner-ref tags forming the m.css parent->child nesting we propagate survival across
_SURVIVOR_INNER_TAGS = (r'innernamespace', r'innerclass', r'innerconcept')

# m.css namespace for the empty <span> sentinel used by _document_all_stuff
_MCSS_NAMESPACE = r'http://mcss.mosra.cz/doxygen/'


def _description_is_empty(desc) -> bool:
    # matches m.css: real content is always wrapped in a child <para>, so bare text doesn't count
    return desc is None or (len(desc) == 0 and (desc.text is None or not desc.text.strip()))


def _is_documented(node) -> bool:
    return not _description_is_empty(node.find(r'briefdescription')) or not _description_is_empty(
        node.find(r'detaileddescription')
    )


def _has_documented_member(compounddef) -> bool:
    for memberdef in compounddef.iterfind(r'sectiondef/memberdef'):
        if _is_documented(memberdef):
            return True
        if memberdef.get(r'kind') == r'enum':
            for enumvalue in memberdef.findall(r'enumvalue'):
                if _is_documented(enumvalue):
                    return True
    return False


def _inject_dummy_brief(node):
    # m.css's _document_all_stuff sentinel: an empty mcss <span> makes a node "appear documented" (so
    # it survives pruning) while rendering as nothing; m.css special-cases the exact '<span></span>'.
    brief = node.find(r'briefdescription')
    if brief is None:
        brief = etree.SubElement(node, r'briefdescription')
    para = etree.SubElement(brief, r'para')
    etree.SubElement(para, f'{{{_MCSS_NAMESPACE}}}span')


def relax_undocumented_pruning(context: Context, documents: Documents):
    # keep undocumented containers that hold documented descendants, and force enumerator tables for
    # documented enums with undocumented values, by synthesizing empty descriptions. extract_all
    # already shows everything via m.css, so there's nothing to do.
    if context.sources.extract_all:
        return

    # pass 1: per container, record own-documentation state, whether it holds a documented member,
    # and its nestable children
    documented = dict()  # id -> own brief/detailed present
    keepworthy = dict()  # id -> documented self, or holds a documented member
    children = dict()  # id -> [child ids]
    for doc, compounddef in compounds(documents, *_SURVIVOR_COMPOUND_KINDS):
        documented[doc.id] = _is_documented(compounddef)
        keepworthy[doc.id] = documented[doc.id] or _has_documented_member(compounddef)
        children[doc.id] = [inner.get(r'refid') for tag in _SURVIVOR_INNER_TAGS for inner in compounddef.findall(tag)]

    # pass 2: a container survives if its subtree (itself + nestable descendants) holds a keepworthy
    # node. memoized; the stack guard is defensive against pathological cycles.
    survives_cache = dict()

    def survives(cid, stack=()) -> bool:
        if cid in survives_cache:
            return survives_cache[cid]
        if cid not in keepworthy:  # foreign/external ref
            return False
        if cid in stack:
            return keepworthy[cid]
        result = keepworthy[cid] or any(survives(k, stack + (cid,)) for k in children.get(cid, ()))
        survives_cache[cid] = result
        return result

    # pass 3: inject into surviving-but-undocumented containers, and into the undocumented values of
    # documented enums (so their enumerator table renders)
    for doc, compounddef in compounds(documents):
        if doc.id in documented and not documented[doc.id] and survives(doc.id):
            _inject_dummy_brief(compounddef)

        for memberdef in compounddef.iterfind(r'sectiondef/memberdef'):
            if memberdef.get(r'kind') != r'enum' or not _is_documented(memberdef):
                continue
            for enumvalue in memberdef.findall(r'enumvalue'):
                if not _is_documented(enumvalue):
                    _inject_dummy_brief(enumvalue)


def delete_junk_documents(context: Context, documents: Documents):
    """Delete the 'file' compounds of markdown and dox files, and the 'dir' compounds of empty directories."""
    suffixes = tuple(doxygen.mangle_name(ext) for ext in (r'.dox', r'.md', r'.markdown'))
    for id in [id for id in documents if id.endswith(suffixes)]:
        delete_document(documents, id, logger=context.verbose_logger)

    # deleting a directory can make its parent empty
    deleted = True
    while deleted:
        deleted = False
        for doc, compounddef in list(compounds(documents, r'dir')):
            inners = compounddef.findall(r'innerfile') + compounddef.findall(r'innerdir')
            if not any(inner.get(r'refid') in documents for inner in inners):
                delete_document(documents, doc.id, logger=context.verbose_logger)
                deleted = True

    for _, compounddef in compounds(documents, r'dir'):
        for inner in compounddef.findall(r'innerfile') + compounddef.findall(r'innerdir'):
            if inner.get(r'refid') not in documents:
                compounddef.remove(inner)


def process_index(context: Context, documents: Documents, headers: list[PublicHeader]):
    """Remove the index entries of deleted compounds, and collect the information about the others in the context."""
    index = documents.get(r'index')
    if index is None:
        return
    context.verbose(rf'Post-processing {index.path}')

    fold_implementation_header_index_entries(
        index.root, {impl.id: header.id for header in headers for impl in header.impls}
    )

    for compound in index.root.findall(r'compound'):
        if compound.get(r'kind') in (r'file', r'dir', r'concept') and compound.get(r'refid') not in documents:
            index.root.remove(compound)

    # enumerate all compound pages and their types for later (e.g. HTML post-process)
    for compound in index.root.findall(r'compound'):
        register_compound(
            context,
            id=require(compound.get(r'refid')).strip(),
            kind=require(compound.get(r'kind')),
            name=require(compound.find(r'name')).text,
            title=r'',
        )
        context.compound_kinds.add(compound.get(r'kind'))


def register_compound(context: Context, id: str, kind: str, name, title):
    assert id
    filename = r'index.html' if id == r'indexpage' else rf'{id}.html'
    compound = {r'refid': id, r'filename': filename, r'kind': kind, r'name': name, r'title': title}
    context.compounds[id] = compound
    context.compound_pages[filename] = compound


def resolve_member_references(context: Context, documents: Documents):
    """Replace each <member> with a copy of the <memberdef> it refers to, because m.css can't resolve them."""
    references = [
        member
        for _, compounddef in compounds(documents, r'file', r'namespace')
        for member in compounddef.iterfind(r'sectiondef/member')
        if member.get(r'refid')
    ]
    if not references:
        return

    memberdefs = {}
    for _, compounddef in compounds(documents):
        for memberdef in compounddef.iterfind(r'sectiondef/memberdef'):
            memberdefs.setdefault(memberdef.get(r'id'), memberdef)

    unresolved = {}
    for member in references:
        memberdef = memberdefs.get(member.get(r'refid'))
        if memberdef is None:
            unresolved[member.get(r'refid')] = True
            continue
        require(member.getparent()).replace(member, copy.deepcopy(memberdef))
    for id in unresolved:
        context.warning(rf"could not resolve <member> reference with id '{id}'!")


def normalize_compounds(context: Context, documents: Documents):
    """Apply the fixups that only need to see one compound at a time."""
    # documented types we can re-link a plain-text <type> to (see resolve_plain_type_references)
    type_ids_by_name = {
        data[r'name']: refid
        for refid, data in context.compounds.items()
        if data.get(r'kind') in (r'class', r'struct', r'union', r'concept') and data.get(r'name')
    }
    type_names_by_id = {id: name for name, id in type_ids_by_name.items()}

    for doc in documents.values():
        if doc.root.tag != r'doxygen':
            continue
        context.verbose(rf'Post-processing {doc.path}')

        compounddef = doc.compounddef
        if compounddef is None:
            context.warning(rf'{doc.path} did not contain a <compounddef>!')
            continue
        id = compounddef.get(r'id')
        if not id:
            context.warning(rf'{doc.path} did not have attribute "id"!')
            continue
        kind = compounddef.get(r'kind')
        if not kind:
            context.warning(rf'{doc.path} did not have attribute "kind"!')
            continue
        name = name_of(compounddef)
        if not name:
            context.warning(rf'{doc.path} did not contain a valid <compoundname>!')
            continue

        title = compounddef.findtext(r'title') or name
        if id not in context.compounds:
            register_compound(context, id=id, kind=kind, name=name, title=title)
        elif not context.compounds[id][r'title']:
            context.compounds[id][r'title'] = title
        subpages = {rf'{ref.get("refid")}.html' for ref in compounddef.findall(r'innerpage')}
        if subpages:
            context.subpages[context.compounds[id][r'filename']] = subpages

        normalize_compound(compounddef, kind, name, type_ids_by_name, type_names_by_id)

    context.verbose_value(r'Context.compounds', context.compounds)
    context.verbose_value(r'Context.compound_pages', context.compound_pages)
    context.verbose_value(r'Context.compound_kinds', context.compound_kinds)


def normalize_compound(compounddef, kind: str, name: str, type_ids_by_name: dict, type_names_by_id: dict):
    fixups.fix_programlisting(compounddef)
    fixups.restore_links(compounddef)
    # fold a markdown list's first item back in when it shared a line with a block command
    # (e.g. '@see - @ref a' / '- @ref b'), which doxygen leaves stranded as inline '- ...' text
    fixups.fix_leading_list_item(compounddef)
    fixups.move_lists_into_empty_blocks(compounddef)
    # doxygen 1.11.0 emits a <linebreak/> at the end of a detailed description's final paragraph
    fixups.strip_trailing_paragraph_linebreaks(compounddef)
    # markdown table cell padding survives into the XML in version-dependent amounts
    fixups.strip_table_cell_padding(compounddef)
    # older doxygen leaves a markdown table inline in the paragraph before it
    fixups.split_paragraphs_around_tables(compounddef)
    if doxygen.duplicates_markdown_anchor_link_text():
        fixups.strip_duplicated_ref_text(compounddef)
    # m.css can't handle rich/empty <title>s; the SectionTitleCodeSpans HTML fixer restores the code spans
    fixups.normalize_section_titles(compounddef)

    if kind == r'page':
        fixups.normalize_page_sections(compounddef)
        fixups.fix_nested_tableofcontents(compounddef)
        fixups.strip_toc_section_docs(compounddef)
        return

    fixups.merge_userdefined_sections(compounddef)
    fixups.sort_userdefined_sections(compounddef)
    for section in compounddef.findall(r'sectiondef'):
        fixups.remove_duplicate_members(section)
        fixups.fix_leaked_keywords(section)
        fixups.fix_trailing_return_types(section)
        fixups.normalize_member_definitions(section)
        fixups.resort_members(section, kind)
    # re-link plain-text member types some doxygen versions stopped cross-referencing
    fixups.resolve_plain_type_references(compounddef, type_ids_by_name, name)
    fixups.fix_class_name_references(compounddef, type_names_by_id)

    if kind == r'file':
        for tag in (r'includes', r'includedby', r'incdepgraph', r'invincdepgraph'):
            for node in compounddef.findall(tag):
                compounddef.remove(node)

    if kind in (r'group', r'namespace'):
        fixups.set_innerconcept_prot(compounddef)
        fixups.sort_inner_refs(compounddef)

    if kind == r'concept':
        fixups.normalize_concept_definition(compounddef)


def mark_inline_namespaces(context: Context, documents: Documents):
    ids = {rf'namespace{doxygen.mangle_name(ns)}' for ns in context.inline_namespaces}
    for id in ids & documents.keys():
        require(documents[id].compounddef).set(r'inline', r'yes')
    for doc in documents.values():
        for inner in doc.root.iterfind(r'compounddef/innernamespace'):
            if inner.get(r'refid') in ids:
                inner.set(r'inline', r'yes')


def add_inner_refs(compounddef, refs) -> bool:
    """Add an <innerXXXX> for each (kind, id, name) that the compound does not have."""
    existing_ids = {
        inner.get(r'refid')
        for tag in (r'innerclass', r'innernamespace', r'innerconcept')
        for inner in compounddef.findall(tag)
    }
    changed = False
    for kind, id, name in refs:
        if id in existing_ids:
            continue
        # todo: 'public' isn't necessarily correct
        inner = xml_utils.make_child(compounddef, rf'inner{kind}', refid=id, prot=r'public')
        inner.text = name
        existing_ids.add(id)
        changed = True
    return changed


def add_missing_inner_refs(documents: Documents):
    """Add the <innerXXXX>s that are missing from namespaces and classes."""
    refs_by_outer_name = {}
    for doc, compounddef in compounds(documents, r'namespace', r'struct', r'class', r'union', r'concept'):
        name = name_of(compounddef)
        outer_name = name[: max(name.rfind(r'::'), 0)]
        if not outer_name:
            continue
        kind = compounddef.get(r'kind')
        kind = r'class' if kind in (r'struct', r'union') else kind
        refs_by_outer_name.setdefault(outer_name, []).append((kind, doc.id, name))

    for outer_name, refs in refs_by_outer_name.items():
        ids = [rf'{kind}{doxygen.mangle_name(outer_name)}' for kind in (r'namespace', r'struct', r'class', r'union')]
        doc = next((documents[id] for id in ids if id in documents), None)
        if doc is None:
            continue
        compounddef = require(doc.compounddef)
        if add_inner_refs(compounddef, refs):
            # the same order as versions where doxygen emitted them natively
            fixups.sort_inner_refs(compounddef)


def add_missing_concept_includes(documents: Documents):
    """Copy the <includes> of a sibling compound from the same file to the concepts that have none (doxygen
    1.9.7/1.9.8 dropped it for concepts nested in a sub-namespace)."""
    includes_by_location = {}
    for _, compounddef in compounds(documents, r'class', r'struct', r'union', r'concept'):
        includes = compounddef.find(r'includes')
        location = location_of(compounddef)
        if includes is not None and location:
            includes_by_location.setdefault(location, includes)
    for _, compounddef in compounds(documents, r'concept'):
        includes = includes_by_location.get(location_of(compounddef))
        if includes is not None:
            fixups.add_concept_includes(compounddef, includes)


def add_missing_file_concepts(documents: Documents):
    """Add the <innerconcept>s to the file compounds. Newer doxygen emits them, and m.css then renders a
    'Concepts' section on the file page; older doxygen does not."""
    refs_by_location = {}
    for doc, compounddef in compounds(documents, r'concept'):
        location = location_of(compounddef)
        refs_by_location.setdefault(location, []).append((r'concept', doc.id, name_of(compounddef)))
    for _, compounddef in compounds(documents, r'file'):
        location = location_of(compounddef)
        if not location or location not in refs_by_location:
            continue
        add_inner_refs(compounddef, refs_by_location[location])
        # every version has to have the same sorted, public form
        fixups.set_innerconcept_prot(compounddef)
        fixups.sort_inner_refs(compounddef)


def add_missing_group_concepts(context: Context, documents: Documents):
    """Add the <innerconcept>s to the groups. Doxygen 1.9.3 and 1.9.8 - 1.14 only write them to the tagfile."""
    concepts = {name_of(compounddef): doc.id for doc, compounddef in compounds(documents, r'concept')}
    groups = {doc.id: doc for doc, _ in compounds(documents, r'group')}
    if not concepts or not groups or not context.tagfile_path.exists():
        return
    for compound in xml_utils.read(context.tagfile_path).iterfind(r'compound[@kind="group"]'):
        doc = groups.get(Path(compound.findtext(r'filename') or r'').stem)
        names = [concept.text for concept in compound.iterfind(r'concept')]
        refs = [(r'concept', concepts[name], name) for name in names if name in concepts]
        if doc is None or not refs:
            continue
        compounddef = require(doc.compounddef)
        if add_inner_refs(compounddef, refs):
            fixups.sort_inner_refs(compounddef)


def link_constraints(context: Context, documents: Documents):
    """Link the names in requires clauses, constrained types and the definitions of concepts."""
    targets = {
        name: fixups.LinkTarget(
            is_concept=True,
            attributes={r'refid': page, r'kindref': r'compound', r'external': context.cppref_tagfile.name},
        )
        for name, page in CPPREFERENCE_CONCEPTS.items()
    }
    for doc, compounddef in compounds(documents, r'namespace', r'struct', r'class', r'union', r'concept'):
        name = name_of(compounddef)
        kind = compounddef.get(r'kind')
        has_page = context.sources.extract_all or _is_documented(compounddef)
        linkable = has_page and kind != r'namespace' and compounddef.get(r'prot') != r'private'
        attributes = {r'refid': doc.id, r'kindref': r'compound'} if linkable else None
        targets[name] = fixups.LinkTarget(is_concept=kind == r'concept', attributes=attributes)
        # the members can hide a concept that is in an outer scope
        for member_name in {member.text for member in compounddef.iterfind(r'sectiondef/memberdef/name')}:
            if member_name != name.rpartition(r'::')[2]:
                targets.setdefault(rf'{name}::{member_name}', fixups.LinkTarget(is_concept=False, attributes=None))

    for _, compounddef in compounds(documents):
        kind = compounddef.get(r'kind')
        if kind in (r'page', r'dir', r'example'):
            continue
        scope = r'' if kind in (r'file', r'group') else name_of(compounddef)
        fixups.link_constraints(compounddef, targets, scope)
        class_parameters = fixups.template_parameter_names(compounddef)
        for member in compounddef.iterfind(r'sectiondef/memberdef'):
            scope_of_member = (member.findtext(r'qualifiedname') or scope).rpartition(r'::')[0] or scope
            fixups.link_constraints(member, targets, scope_of_member, class_parameters)


def preprocess_tagfile(context: Context, documents: Documents, headers: list[PublicHeader], member_ids: dict):
    """Normalise the generated tagfile and fold the implementation headers into it, so other projects get
    version-independent output where everything is in the public header."""
    if not context.generate_tagfile or not context.tagfile_path or not context.tagfile_path.exists():
        return
    root = xml_utils.read(context.tagfile_path)
    normalize_tagfile(root, collect_namespace_member_keys(documents))
    if headers:
        context.verbose(rf"Folding implementation headers in '{context.tagfile_path}'")
        fold_implementation_headers_in_tagfile(root, headers)
    replace_tagfile_anchors(root, member_ids)
    # always re-serialise so the xml declaration is canonical regardless of doxygen version (doxygen
    # emits "standalone='yes' ?>", lxml the plain form); body whitespace is preserved either way
    xml_utils.write(root, context.tagfile_path)


def preprocess_xml(context: Context):
    assert context is not None
    assert isinstance(context, Context)

    documents = load_documents(context.temp_xml_dir)
    if not documents:
        return
    context.verbose(rf'Post-processing {len(documents) + len(context.tagfiles)} XML files...')

    headers = find_implementation_headers(context, documents)
    delete_junk_documents(context, documents)
    replace_ids(context, documents, make_directory_ids(context, documents))
    process_index(context, documents, headers)
    # before the headings are flattened, because a heading can contain a reference to a #define
    resolve_define_refs(context, documents)
    if doxygen.has_unresolved_member_references():
        resolve_member_references(context, documents)
    normalize_compounds(context, documents)
    mark_inline_namespaces(context, documents)

    # the nodes are extracted before the passes that add and sort the inner refs, and merged after them
    extracted = extract_implementation_nodes(documents, headers)
    add_missing_inner_refs(documents)
    add_missing_concept_includes(documents)
    add_missing_file_concepts(documents)
    add_missing_group_concepts(context, documents)
    if headers:
        merge_implementation_nodes(context, documents, headers, extracted)
        delete_implementation_headers(context, documents, headers)
        relink_implementation_headers(context, documents, headers)

    relax_undocumented_pruning(context, documents)
    link_constraints(context, documents)

    # after the implementation headers are merged, because that moves members to other pages
    member_ids = make_member_ids(documents)
    context.old_anchors = old_anchors_by_page(member_ids)
    preprocess_tagfile(context, documents, headers, member_ids)
    replace_ids(context, documents, member_ids)
    save_documents(documents, logger=context.verbose_logger)


# elements whose internal text must never be rewritten into <ref>s; their tails are still prose
DEFINE_REF_EXCLUSIONS = frozenset(
    (
        r'anchor',
        r'computeroutput',
        r'docbookonly',
        r'dot',
        r'formula',
        r'htmlonly',
        r'image',
        r'javadoccode',
        r'javadocliteral',
        r'latexonly',
        r'manonly',
        r'plantuml',
        r'preformatted',
        r'programlisting',
        r'ref',
        r'rtfonly',
        r'ulink',
        r'verbatim',
        r'xmlonly',
    )
)


def collect_defines(root, defines: typing.Optional[dict] = None) -> dict:
    """
    Collect documented #defines from a doxygen compound tree as {name: refid}, refid being the
    <memberdef> id (compound id + '_1' + anchor) that a <ref kindref="member"> resolves against.
    A name documented in more than one place keeps the lexicographically-smallest refid so the
    pick is deterministic.
    """
    if defines is None:
        defines = dict()
    for memberdef in root.iter(r'memberdef'):
        if memberdef.get(r'kind') != r'define':
            continue
        refid = memberdef.get(r'id')
        name = memberdef.findtext(r'name')
        if not refid or not name or refid.rfind(r'_1') <= 0:
            continue
        prev = defines.get(name)
        if prev is None or refid < prev:
            defines[name] = refid
    return defines


def define_ref_pattern(defines: dict) -> re.Pattern:
    names = sorted(defines, key=lambda n: (-len(n), n))
    return re.compile(r'(?<![a-zA-Z0-9_#])#(' + r'|'.join(re.escape(n) for n in names) + r')(?![a-zA-Z0-9_])')


def _resolve_define_refs_in_text(parent, defines: dict, pattern: re.Pattern) -> bool:
    changed = False

    def substitute(text):
        matches = list(pattern.finditer(text))
        if not matches:
            return None
        refs = []
        for i, m in enumerate(matches):
            ref = etree.Element(r'ref', attrib={r'refid': defines[m[1]], r'kindref': r'member'})
            ref.text = m[1]
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            ref.tail = text[m.end() : end] or None
            refs.append(ref)
        return (text[: matches[0].start()] or None, refs)

    if parent.text:
        subst = substitute(parent.text)
        if subst is not None:
            parent.text, refs = subst
            for i, ref in enumerate(refs):
                parent.insert(i, ref)
            changed = True

    for child in list(parent):
        if child.tag not in DEFINE_REF_EXCLUSIONS:
            changed = _resolve_define_refs_in_text(child, defines, pattern) or changed
        if child.tail:
            subst = substitute(child.tail)
            if subst is not None:
                child.tail, refs = subst
                pos = parent.index(child)
                for i, ref in enumerate(refs):
                    parent.insert(pos + 1 + i, ref)
                changed = True

    return changed


def resolve_define_refs_in_tree(root, defines: dict, pattern: typing.Optional[re.Pattern] = None) -> bool:
    """
    Rewrite doxygen's failed explicit-link requests to documented #defines into real <ref> elements.

    Doxygen resolves '#NAME' and '@ref NAME' by searching the referencing scope, and macros only ever
    match when that scope is a file, so from a page (which has none) no spelling of a macro reference
    works; some versions fail even from file scope. A failed request survives into the XML as the
    literal text '#NAME', which makes it precisely recoverable here: swap it for the <ref> doxygen
    would have emitted, and m.css renders the usual m-doc link.
    """
    if not defines:
        return False
    pattern = pattern or define_ref_pattern(defines)
    changed = False
    for elem in root.iter(r'briefdescription', r'detaileddescription', r'inbodydescription'):
        changed = _resolve_define_refs_in_text(elem, defines, pattern) or changed
    return changed


def unlink_code_refs(root) -> bool:
    """
    Unwrap <ref>s inside <computeroutput> and <programlisting> back to plain text.

    Doxygen cross-references identifiers inside code inconsistently: 1.15+ does it in inline code
    spans where earlier versions leave text, and 1.14.0 alone declines to do it in the code blocks of
    a page that came from a comment (poxy's synthetic .dox pages). m.css discards these refs and
    re-highlights the reconstructed text with pygments regardless, so dropping them cannot change the
    HTML, and it removes the whole class of divergence.
    """
    changed = False
    for code in root.iter(r'computeroutput', r'programlisting'):
        for ref in list(code.iter(r'ref')):
            parent = require(ref.getparent())
            text = (ref.text or r'') + (ref.tail or r'')
            prev = ref.getprevious()
            if prev is not None:
                prev.tail = (prev.tail or r'') + text
            else:
                parent.text = (parent.text or r'') + text
            parent.remove(ref)
            changed = True
    return changed


_AUTOTOC_ANCHOR = re.compile(r'autotoc_md[0-9]+')
_NOT_A_LETTER = re.compile(r'[\W\d_]+')


def strip_markdown_file_anchors(root) -> bool:
    """
    Remove the synthetic <anchor>s doxygen adds to a page generated from a markdown file:

      - the top-of-file one, whose id ends in 'md_<mangled source path>' (the mangling is both version-
        and build-path-dependent)
      - the 'autotoc_md<N>' fallback for a heading poxy left unlabelled, which is only ever the page's
        title heading. N comes from a counter global to the whole run, so it renumbers whenever a page
        is added anywhere in the project.

    Neither is a link target anybody can sensibly use, so both exist only to break convergence.
    """
    changed = False
    compounddef = root.find(r'compounddef')
    location = location_of(compounddef) if compounddef is not None else None
    # letters only, because each version of doxygen mangles the other characters in a different way
    file_name = _NOT_A_LETTER.sub(r'', Path(location).stem) if location else r''
    for anchor in list(root.iter(r'anchor')):
        anchor_id = anchor.get(r'id') or r''
        i = anchor_id.rfind(r'_1')
        local = anchor_id[i + 2 if i >= 0 else 0 :]
        is_file_anchor = local.startswith(r'md_') and _NOT_A_LETTER.sub(r'', local).endswith(file_name)
        if not is_file_anchor and not _AUTOTOC_ANCHOR.fullmatch(local):
            continue
        parent = require(anchor.getparent())
        if anchor.tail:
            prev = anchor.getprevious()
            if prev is not None:
                prev.tail = (prev.tail or r'') + anchor.tail
            else:
                # older doxygen puts the anchor and the prose in one para; also drop the space it leaves
                text = (parent.text or r'') + anchor.tail
                parent.text = text.lstrip() if not (parent.text or r'').strip() else text
        parent.remove(anchor)
        if parent.tag == r'para' and not len(parent) and not (parent.text or r'').strip():
            require(parent.getparent()).remove(parent)
        changed = True
    return changed


def read_index_define_names(dir) -> set:
    """Read the names of all #defines listed in a doxygen output directory's index.xml."""
    names = set()
    index_path = Path(dir, r'index.xml')
    if not index_path.is_file():
        return names
    root = xml_utils.read(index_path)
    if root.tag != r'doxygenindex':
        return names
    for member in root.iter(r'member'):
        if member.get(r'kind') != r'define':
            continue
        name = member.findtext(r'name')
        if name:
            names.add(name)
    return names


def resolve_define_refs(context: Context, documents: Documents):
    documents = {id: doc for id, doc in documents.items() if doc.root.tag == r'doxygen'}
    defines = dict()
    for doc in documents.values():
        collect_defines(doc.root, defines)

    pattern = define_ref_pattern(defines)
    for doc in documents.values():
        unlink_code_refs(doc.root)
        strip_markdown_file_anchors(doc.root)
        if resolve_define_refs_in_tree(doc.root, defines, pattern):
            context.verbose(rf'Resolved #define references in {doc.path}')


_TYPE_KINDS = (r'class', r'struct', r'union', r'concept')


def _identifier_of(node) -> typing.Optional[str]:
    name = node.findtext(r'name')
    return name if name and re.fullmatch(r'[a-zA-Z0-9_:]+', name) else None


def collect_names(root, names: dict):
    """Collect the names in an index or tagfile that the syntax highlighter has to know about."""
    for compound in root.findall(r'compound'):
        kind = compound.get(r'kind')
        name = _identifier_of(compound)
        if name is None or kind not in (r'namespace', *_TYPE_KINDS):
            continue
        names[r'namespaces' if kind == r'namespace' else r'types'].add(name)
        collect_member_names(compound, name, names)


def collect_member_names(compound, compound_name: str, names: dict):
    enums = {}
    enum_values = []
    for member in compound.findall(r'member'):
        kind = member.get(r'kind')
        name = _identifier_of(member)
        refid = member.get(r'refid')
        if name is None:
            continue
        qualified_name = rf'{compound_name}::{name}'
        if kind == r'namespace':
            names[r'namespaces'].add(qualified_name)
        elif kind == r'function':
            if not name.startswith(r'operator'):
                names[r'functions'].add(qualified_name)
        elif kind in (*_TYPE_KINDS, r'typedef', r'enum'):
            names[r'types'].add(qualified_name)
            if kind == r'enum' and refid:
                enums[refid] = qualified_name
        elif kind == r'enumvalue' and refid:
            enum_values.append((refid, name))
        elif kind == r'enumeration':  # tagfiles
            names[r'types'].add(qualified_name)
            names[r'enums'].update(rf'{qualified_name}::{value.text}' for value in member.findall(r'enumvalue'))
    for refid, name in enum_values:
        for enum_refid, enum_name in enums.items():
            if refid.startswith(rf'{enum_refid}-'):
                names[r'enums'].add(rf'{enum_name}::{name}')


def symbol_names(index) -> set:
    """The unqualified names of the symbols in an index.xml."""
    symbols = [c for c in index.findall(r'compound') if c.get(r'kind') in (r'namespace', *_TYPE_KINDS)]
    names = {_identifier_of(symbol) for symbol in (*symbols, *index.iter(r'member'))}
    return {name.rpartition(r'::')[2] for name in names if name}


def drop_hidden_autolinks(autolinks, symbols: set) -> tuple:
    """Remove the default autolinks that match the name of one of the symbols."""
    defaults = [link for link in autolinks if link in Defaults.autolinks.items()]
    any_default = re.compile('|'.join(rf'(?:{pattern})' for pattern, _ in defaults))
    matched = [name for name in symbols if any_default.fullmatch(name)]
    hidden = {link for link in defaults if any(re.fullmatch(link[0], name) for name in matched)}
    return tuple(link for link in autolinks if link not in hidden)


def parse_xml(context: Context):
    assert context is not None
    assert isinstance(context, Context)

    xml_files = [Path(context.temp_xml_dir, r'index.xml')]
    xml_files += [coerce_path(f) for f, _ in context.tagfiles.values()]
    if context.generate_tagfile and context.tagfile_path:
        xml_files.append(context.tagfile_path)

    names = {k: set() for k in (r'namespaces', r'types', r'enums', r'functions', r'macros')}
    for xml_file in xml_files:
        if not xml_file.is_file():
            continue
        root = xml_utils.read(xml_file)
        if root.tag not in (r'doxygenindex', r'tagfile'):
            continue
        context.verbose(rf'Extracting type information from {xml_file}')
        collect_names(root, names)

        # #defines are file/group members rather than compounds; collect their names for macro
        # highlighting, and to decide whether the macros index page gets a navbar link
        if root.tag == r'doxygenindex':
            context.autolinks = drop_hidden_autolinks(context.autolinks, symbol_names(root))
            for member in root.iter(r'member'):
                if member.get(r'kind') == r'define':
                    context.has_macros = True
                    names[r'macros'].add(_identifier_of(member))

    # add to syntax highlighter
    for kind, values in names.items():
        values.discard(None)
        if values:
            getattr(context.code_blocks, kind).add(regex_trie(*values))
    context.verbose_object(r'Context.code_blocks', context.code_blocks)


def clean_xml(context: Context, dir):
    """Indent the XML files in a directory."""
    save_documents(load_documents(dir), logger=context.verbose_logger)


def compile_regexes(context: Context):
    assert context is not None
    assert isinstance(context, Context)

    # the code_blocks sets are collected as set[str] then replaced in-place with compiled patterns;
    # likewise autolinks goes from (str, str) pairs to (Pattern, str). the slots change type, so write
    # through an untyped view (CodeBlocks/Context declare the collected, pre-compile, types)
    cb = context.code_blocks
    cb_out = typing.cast(typing.Any, cb)
    cb_out.namespaces = regex_or(cb.namespaces, pattern_prefix=r'(?:::)?', pattern_suffix=r'(?:::)?')
    cb_out.types = regex_or(cb.types, pattern_prefix=r'(?:::)?', pattern_suffix=r'(?:::)?')
    cb_out.enums = regex_or(cb.enums, pattern_prefix=r'(?:::)?')
    cb_out.functions = regex_or(cb.functions, pattern_prefix=r'(?:::)?')
    cb_out.macros = regex_or(cb.macros)

    def compile_autolink(expr: str) -> re.Pattern:
        return re.compile(rf'(?<![a-zA-Z_])(?:{expr})(?![a-zA-Z_])')

    autolinks = tuple([(compile_autolink(expr), uri) for expr, uri in context.autolinks])
    # joining expressions renumbers their groups, which would break any backreferences
    context.any_groupless_autolink = compile_autolink(
        '|'.join(
            rf'(?:{expr})' for (expr, _), (compiled, _) in zip(context.autolinks, autolinks) if not compiled.groups
        )
    )
    typing.cast(typing.Any, context).autolinks = autolinks
