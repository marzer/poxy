#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Discrete, individually-documented fixes for Doxygen's XML quirks.

Each function here addresses one specific Doxygen misbehaviour, operates on a single element
(a <compounddef> or <sectiondef>) using only local state, and returns True if it changed anything.
They are applied per-file by pipeline/xml.py's preprocess_xml. This is the structured heart of
poxy's man-in-the-middle layer: closing a convergence gap should mean adding or adjusting one
named fix here, with a docstring stating the quirk (and Doxygen version, where relevant).

The stateful, cross-file machinery (implementation-header extraction, the <doxygenindex> pass,
the >=1.9.7 member-reference resolution, missing-inner-node synthesis) deliberately stays in
preprocess_xml, since those passes share accumulators and are not independent per-element fixes.
"""

import copy
import functools
import re
import typing

from ..mdfilter import SENTINEL_LINK
from ..xml_utils import is_blank, require

# sentinels used to smuggle inline code spans through m.css's plain-text section-heading rendering;
# injected by normalize_section_titles (pre-m.css) and restored by the SectionTitleCodeSpans HTML fixer
# (post-m.css). they are plain lowercase ASCII so html.escape() leaves them untouched, and m.css does not
# insert <wbr> word-breaks into heading text, so they survive intact.
SECTION_TITLE_CODE_BEGIN = r'poxysectiontitlecodebegin'
SECTION_TITLE_CODE_END = r'poxysectiontitlecodeend'

_ZERO_WIDTH_SPACE = '\u200b'

# sentinel marking a deduced 'auto' return type (marzer/poxy#26); injected into <type> here and turned back
# into 'auto' (or used to drop a redundant '-> auto') by the ReturnTypes HTML fixer. plain lowercase ASCII
# with no '_' so m.css's add_wbr() leaves it intact.
DEDUCED_AUTO_RETURN_TYPE = r'poxydeducedautoreturntype'

# private-use characters that stand for the <ref>s of an element, see _inline_text()
_FIRST_REF_CHAR = '\ue000'
_LAST_REF_CHAR = '\uf8ff'


def _inline_text(elem) -> tuple:
    """Returns the text of an element, where character _FIRST_REF_CHAR + i stands for child i, and the children."""
    refs = list(elem)
    text = elem.text or r''
    for i, ref in enumerate(refs):
        text += chr(ord(_FIRST_REF_CHAR) + i) + (ref.tail or r'')
    return (text, refs)


def _set_inline_text(elem, text: str, refs: list) -> bool:
    """The inverse of _inline_text()."""
    if (text, refs) == _inline_text(elem):
        return False
    for child in list(elem):
        elem.remove(child)
    parts = re.split(rf'([{_FIRST_REF_CHAR}-{_LAST_REF_CHAR}])', text)
    elem.text = parts[0] or None
    for char, tail in zip(parts[1::2], parts[2::2]):
        ref = refs[ord(char) - ord(_FIRST_REF_CHAR)]
        ref.tail = tail or None
        elem.append(ref)
    return True


def _link_matches(elem, pattern: re.Pattern, get_ref) -> bool:
    """Wrap each match of a pattern in a <ref>. get_ref(match) returns the attributes, or None for no link."""
    text, refs = _inline_text(elem)

    def substitute(m) -> str:
        attributes = get_ref(m)
        if attributes is None:
            return m[0]
        refs.append(elem.makeelement(r'ref', attributes))
        refs[-1].text = m[0]
        return chr(ord(_FIRST_REF_CHAR) + len(refs) - 1)

    text = pattern.sub(substitute, text)
    return len(refs) > len(elem) and _set_inline_text(elem, text, refs)


def _collapse_codeline_highlights(codeline) -> bool:
    """Merge a <codeline>'s <highlight> spans into a single class="normal" span, preserving the text +
    <sp/>/<ref> sequence. Doxygen's lexer partitions and classifies these spans differently across versions
    (e.g. 'this'/'for' as keywords on newer doxygen, plain on older), but m.css discards the classes entirely
    and re-highlights the reconstructed text via pygments, so collapsing them makes the programlisting
    byte-identical across versions with zero effect on the rendered output."""
    highlights = codeline.findall(r'highlight')
    if not highlights or (len(highlights) == 1 and highlights[0].get(r'class') == r'normal'):
        return False
    merged = codeline.makeelement(r'highlight', {r'class': r'normal'})

    def append_text(s):
        if not s:
            return
        kids = list(merged)
        if kids:
            kids[-1].tail = (kids[-1].tail or r'') + s
        else:
            merged.text = (merged.text or r'') + s

    for h in highlights:
        append_text(h.text)
        for child in list(h):  # moving preserves each child's own tail
            merged.append(child)
        append_text(h.tail)
    idx = list(codeline).index(highlights[0])
    for h in highlights:
        codeline.remove(h)
    codeline.insert(idx, merged)
    return True


def fix_programlisting(compounddef) -> bool:
    """Clean up <programlisting> blocks: strip zero-width-joiner mangling, drop empty <highlight>
    blocks, recover an explicitly-set file type that Doxygen dropped, map .ascii -> .shell-session, and
    collapse version-dependent highlight-class spans into a single normal span per line."""
    changed = False
    for programlisting in compounddef.iterdescendants(tag="programlisting"):
        # fix &amp;zwj; mangling (zero-width joiners don't make sense in code blocks anyways)
        for descendant in programlisting.iterdescendants():
            if descendant.text:
                new_text = descendant.text.replace('&amp;zwj;', '').replace('&zwj;', '')
                if new_text != descendant.text:
                    descendant.text = new_text
                    changed = True
            if descendant.tail:
                new_text = descendant.tail.replace('&amp;zwj;', '').replace('&zwj;', '')
                if new_text != descendant.tail:
                    descendant.tail = new_text
                    changed = True
        # delete highlight blocks that contribute absolutely nothing:
        for highlight in programlisting.iterdescendants(tag="highlight"):
            if not highlight.text and not highlight.tail and not len(highlight):
                highlight.getparent().remove(highlight)
                changed = True
                continue
        # fix <programlisting> losing the file type if we've set it explicitly
        if not programlisting.get(r'filename') and len(programlisting) >= 2 and programlisting[0].tag == 'codeline':
            codeline = programlisting[0]
            if len(codeline) == 1 and codeline[0].tag == 'highlight':
                highlight = codeline[0]
                if len(highlight) <= 1 and highlight.text:
                    m = re.fullmatch(r"[{]([.][a-zA-Z0-9_-]+)[}]", highlight.text)
                    if m:
                        programlisting.set('filename', m[1])
                        programlisting.remove(codeline)
                        changed = True
        # map .ascii -> .shell-session
        if programlisting.get(r'filename') == '.ascii':
            programlisting.set('filename', '.shell-session')
            changed = True
        # collapse version-dependent highlight-class spans
        for codeline in programlisting.findall(r'codeline'):
            changed |= _collapse_codeline_highlights(codeline)
    return changed


def _merge_section_description(section, description):
    if description is None or not len(description):
        return
    existing = section.find(r'description')
    if existing is None:
        section.find(r'header').addnext(description)
        return
    for para in list(description):
        existing.append(para)


def merge_userdefined_sections(compounddef) -> bool:
    """Doxygen emits a separate <sectiondef> per user-defined section even when several share the
    same header; merge those with identical header text into the first one."""
    changed = False
    sectiondefs = [s for s in compounddef.findall(r'sectiondef') if s.get(r'kind') == r'user-defined']
    sections_with_headers = dict()
    for section in sectiondefs:
        header = section.find(r'header')
        if header is not None and header.text:
            if header.text not in sections_with_headers:
                sections_with_headers[header.text] = []
            sections_with_headers[header.text].append(section)
    for key, vals in sections_with_headers.items():
        if len(vals) > 1:
            first_section = vals.pop(0)
            for section in vals:
                _merge_section_description(first_section, section.find(r'description'))
                for member in section.findall(r'memberdef'):
                    section.remove(member)
                    first_section.append(member)
                compounddef.remove(section)
                changed = True
    return changed


def sort_userdefined_sections(compounddef) -> bool:
    """Sort user-defined sections (those with a <header>) by their header text, so their order is
    deterministic rather than dependent on Doxygen's emission order."""
    changed = False
    sectiondefs = [s for s in compounddef.findall(r'sectiondef') if s.get(r'kind') == r'user-defined']
    sectiondefs = [s for s in sectiondefs if s.find(r'header') is not None]
    for section in sectiondefs:
        compounddef.remove(section)
    sectiondefs.sort(key=lambda s: s.find(r'header').text or '')
    for section in sectiondefs:
        compounddef.append(section)
        changed = True
    return changed


def remove_duplicate_members(section) -> bool:
    """Remove <memberdef> entries Doxygen lists more than once (same id) within a section."""
    changed = False
    ids = set()
    for member in section.findall(r'memberdef'):
        if member.get(r'id') in ids:
            section.remove(member)
            changed = True
        ids.add(member.get(r'id'))
    return changed


# the attribute of a <memberdef> that has the same meaning, if there is one
_KEYWORD_ATTRIBUTES = {
    r'constexpr': (r'constexpr', r'yes'),
    r'constinit': (r'constinit', r'yes'),
    r'consteval': (r'consteval', r'yes'),
    r'explicit': (r'explicit', r'yes'),
    r'static': (r'static', r'yes'),
    r'friend': None,
    r'extern': None,
    r'inline': (r'inline', r'yes'),
    r'virtual': (r'virt', r'virtual'),
}
_LEAKED_KEYWORD = re.compile(rf'^({"|".join(_KEYWORD_ATTRIBUTES)})(?:\s+|$)|\s+({"|".join(_KEYWORD_ATTRIBUTES)})$')


def fix_leaked_keywords(section) -> bool:
    """Strip declaration keywords (constexpr, static, friend, virtual, ...) that Doxygen leaks into
    the member <type>, promoting them to their proper attributes instead."""
    changed = False
    for member in section.findall(r'memberdef'):
        type = member.find(r'type')
        if type is None or member.get(r'kind') not in (r'friend', r'function', r'variable'):
            continue
        text, refs = _inline_text(type)
        while m := _LEAKED_KEYWORD.search(text):
            changed = True
            keyword = m[1] or m[2]
            if _KEYWORD_ATTRIBUTES[keyword]:
                member.set(*_KEYWORD_ATTRIBUTES[keyword])
            text = text[: m.start()] + text[m.end() :]
            if keyword == r'friend' and not text and member.get(r'kind') == r'variable':
                text = r'friend'
                break
        _set_inline_text(type, text, refs)
    return changed


_FUNCTION_SUFFIX = re.compile(r'(?:\s*\b(?:override|final)\b)*\s*(?:=\s*(?:0|default|delete))?\s*$')
_CPP_LITERAL = r'''"(?:\\.|[^"\\\n])*"|(?<![0-9a-fA-F])'(?:\\.|[^'\\\n])*\''''
_BRACKET_ARROW_OR_LITERAL = re.compile(rf'[()]|->|{_CPP_LITERAL}')


def _split_trailing_return_type(argsstring: str) -> tuple:
    """'(int x) const -> T override' becomes ('(int x) const override', 'T'). The type is empty if there is none."""
    depth = 0
    for m in _BRACKET_ARROW_OR_LITERAL.finditer(argsstring):
        if m[0] in (r'(', r')'):
            depth += 1 if m[0] == r'(' else -1
        elif m[0] == r'->' and not depth:
            suffix = require(_FUNCTION_SUFFIX.search(argsstring, m.end()))
            return (argsstring[: m.start()].rstrip() + suffix[0].rstrip(), argsstring[m.end() : suffix.start()].strip())
    return (argsstring, r'')


def fix_trailing_return_types(section) -> bool:
    """Fix Doxygen's mangling of trailing return types: the '-> void -> auto' bug
    (https://github.com/mosra/m.css/issues/94) and 'auto foo() -> auto' redundancy
    (https://github.com/marzer/poxy/issues/26)."""
    changed = False
    members = [m for m in section.findall(r'memberdef') if m.get(r'kind') in (r'friend', r'function')]

    for member in members:
        type_elem = member.find(r'type')
        args_elem = member.find(r'argsstring')
        if type_elem is None or args_elem is None or not args_elem.text:
            continue

        # fix "derived &=default" and "int final" as the type (1.11 - 1.17)
        type_text, refs = _inline_text(type_elem)
        match = require(_FUNCTION_SUFFIX.search(type_text))
        suffix = match[0].strip()
        if suffix:
            args_elem.text += suffix if suffix.startswith(r'=') else rf' {suffix}'
            changed |= _set_inline_text(type_elem, type_text[: match.start()], refs)

        if type_elem.text != r'auto' or args_elem.text.find(r'decltype') != -1:
            continue

        # fix "-> void -> auto" bug (https://github.com/mosra/m.css/issues/94)
        args, trailing_return_type = _split_trailing_return_type(args_elem.text)
        if trailing_return_type:
            args_elem.text = args
            trailing_return_type = re.sub(r'\s+', r' ', trailing_return_type)
            trailing_return_type = re.sub(r'(::|<)\s+', r'\1', trailing_return_type)
            trailing_return_type = re.sub(r'\s+(::|[<>*&])', r'\1', trailing_return_type)
            type_elem.text = trailing_return_type
            # newer doxygen resolves the trailing type into <definition> too ('int test::f' not 'auto test::f');
            # mirror that so the definition string converges across versions
            def_elem = member.find(r'definition')
            if def_elem is not None and def_elem.text and def_elem.text.startswith(r'auto '):
                def_elem.text = trailing_return_type + def_elem.text[len(r'auto') :]
            changed = True
            continue

        # fix "auto foo() -> auto" redundancy (https://github.com/marzer/poxy/issues/26)
        if args_elem.text == r'()':
            type_elem.text = DEDUCED_AUTO_RETURN_TYPE
            changed = True
            continue
    return changed


def normalize_member_definitions(section) -> bool:
    """Iron out older-doxygen <definition>/<location> string quirks so they match newer versions:
    - a leading 'constexpr ' (already captured as an attribute; newer doxygen drops it from the string,
      but keeps it mid-string as in 'static constexpr')
    - the redundant 'typedef' in a 'using X = typedef Y' alias definition
    - bodyend="-1" on a single-line body (newer doxygen emits the real line, which equals bodystart)
    """
    changed = False
    for member in section.findall(r'memberdef'):
        def_elem = member.find(r'definition')
        if def_elem is not None and def_elem.text:
            new_text = re.sub(r'^(?:constexpr|consteval|constinit)\s+', r'', def_elem.text)
            if member.get(r'kind') == r'typedef':
                # alias form drifted across versions: '= typedef int' (<=1.9.x), '=  int' (1.14/1.15),
                # '= int' (1.16+). normalise all to the clean single-space form.
                new_text = re.sub(r'=\s+(?:typedef\s+)?', r'= ', new_text)
            if new_text != def_elem.text:
                def_elem.text = new_text
                changed = True
        loc = member.find(r'location')
        if loc is not None and loc.get(r'bodyend') == r'-1' and loc.get(r'bodystart'):
            loc.set(r'bodyend', loc.get(r'bodystart'))
            changed = True
    return changed


def add_concept_includes(compounddef, includes_template) -> bool:
    """Back-fill a concept's <includes> from a sibling compound in the same file. Doxygen 1.9.7/1.9.8
    dropped <includes> for concepts nested in a sub-namespace; newer/older versions keep it. Inserts a
    copy right after <compoundname> (doxygen's position) when the concept has none."""
    if compounddef.find(r'includes') is not None:
        return False
    name = compounddef.find(r'compoundname')
    if name is None:
        return False
    includes = copy.deepcopy(includes_template)
    includes.tail = name.tail
    compounddef.insert(list(compounddef).index(name) + 1, includes)
    return True


_CPP_COMMENT_OR_LITERAL = re.compile(rf'//[^\n]*|/\*.*?\*/|{_CPP_LITERAL}', flags=re.S)


def _format_concept_body(body: str) -> str:
    """Remove the comments, the blank lines and the outer indentation from the constraint of a concept."""
    body = _CPP_COMMENT_OR_LITERAL.sub(lambda m: r'' if m[0].startswith(r'/') else m[0], body)
    first, *rest = body.strip().split('\n')
    lines = []
    for line in rest:
        code = line.strip().replace('\t', ' ')
        if code:
            indent = line[: len(line) - len(line.lstrip())].expandtabs(4)
            lines.append((len(indent), code))
    margin = min((indent for indent, _ in lines), default=0)
    # a continued expression is one level deeper than the concept, but a bracket is not
    if any(indent == margin and code != r'{' and code[0] not in r')]}' for indent, code in lines):
        margin -= 4
    return '\n'.join([first.rstrip(), *(r' ' * (indent - margin) + code for indent, code in lines)])


def normalize_concept_definition(compounddef) -> bool:
    """Replace the <initializer> of a concept with its complete definition:
    - the defaults of the template parameters ('typename T double' in every doxygen version)
    - without comments, which versions before 1.16 remove
    - without the indentation it has in the source file

    Also drop the <conceptparts> (1.16+), which have the same information.
    """
    changed = False
    for parts in compounddef.findall(r'conceptparts'):
        compounddef.remove(parts)
        changed = True

    init = compounddef.find(r'initializer')
    params = compounddef.find(r'templateparamlist')
    if init is None or params is None:
        return changed
    text, refs = _inline_text(init)
    m = re.match(r'\s*template\b.*?\bconcept\s+[^=]+=\s*(?=\S)', text, flags=re.S)
    if not m:
        return changed

    signature = []
    for param in params.findall(r'param'):
        parts = [
            r''.join(e.itertext()).strip() for e in (param.find(r'type'), param.find(r'declname')) if e is not None
        ]
        default = param.find(r'defval')
        if default is not None:
            parts += [r'=', r''.join(default.itertext()).strip()]
        signature.append(r' '.join(parts))
    name = (compounddef.findtext(r'compoundname') or r'').rpartition(r'::')[2].strip()
    body = _format_concept_body(text[m.end() :]).rstrip(r';')
    changed |= _set_inline_text(init, f'template <{", ".join(signature)}>\nconcept {name} = {body};', refs)
    return changed


def resort_members(section, compound_kind) -> bool:
    """Re-sort a section's members into poxy's preferred grouping/order, overriding Doxygen's own
    sorting rules (defines, typedefs, concepts, enums, variables, functions, friends)."""
    changed = False

    # sort_members_by_name = lambda tag: tag.find(r'name').text
    def sort_members_by_name(tag):
        n = tag.find(r'name')
        if n is None:
            return ''
        return '' if n.text is None else n.text

    members = [tag for tag in section.findall(r'memberdef')]
    for tag in members:
        section.remove(tag)
    # fmt: off
    groups = [
        ([tag for tag in members if tag.get(r'kind') == r'define'], True),  #
        ([tag for tag in members if tag.get(r'kind') == r'typedef'], True),
        ([tag for tag in members if tag.get(r'kind') == r'concept'], True),
        ([tag for tag in members if tag.get(r'kind') == r'enum'], True),
        ([tag for tag in members if tag.get(r'kind') == r'variable' and tag.get(r'static') == r'yes'], True),
        ([tag for tag in members if tag.get(r'kind') == r'variable' and tag.get(r'static') == r'no'], compound_kind not in (r'class', r'struct', r'union')),
        ([tag for tag in members if tag.get(r'kind') == r'function' and tag.get(r'static') == r'yes'], True),
        ([tag for tag in members if tag.get(r'kind') == r'function' and tag.get(r'static') == r'no'], True),
        ([tag for tag in members if tag.get(r'kind') == r'friend'], True)
    ]
    # fmt: on
    for group, sort in groups:
        if sort:
            group.sort(key=sort_members_by_name)
        for tag in group:
            members.remove(tag)
            section.append(tag)
            changed = True
    # if we've missed any groups just glob them on the end
    if members:
        members.sort(key=sort_members_by_name)
        changed = True
        for tag in members:
            section.append(tag)
    return changed


@functools.lru_cache(maxsize=1024)
def _enclosing_scopes(scope: str) -> tuple:
    """'a::b' becomes ('a::b::', 'a::', '')."""
    parts = [p for p in re.sub(r'<.*', r'', scope).split(r'::') if p]
    return tuple(r''.join(rf'{p}::' for p in parts[:i]) for i in range(len(parts), -1, -1))


def _resolve_name(name: str, ids_by_name: dict, scope: str):
    """Look up a name in a scope, then in each scope around it."""
    if name.startswith(r'::'):
        return ids_by_name.get(name[2:])
    for enclosing_scope in _enclosing_scopes(scope):
        found = ids_by_name.get(enclosing_scope + name)
        if found is not None:
            return found
    return None


def template_parameter_names(elem) -> set:
    """The names that the template parameter list of a <compounddef> or <memberdef> declares."""
    names = set()
    for param in elem.iterfind(r'templateparamlist/param'):
        name = param.findtext(r'declname')
        type = param.find(r'type')
        if not name and type is not None:
            # 'typename T'
            m = re.search(r'[\s.]([a-zA-Z_]\w*)$', r''.join(type.itertext()))
            name = m[1] if m else None
        names.add(name)
    return names - {None}


def _signature_parts(elem) -> typing.Iterator:
    """The elements of a <compounddef> or <memberdef> that contain C++ code, without the members of a class."""
    parents = [elem]
    if elem.tag == r'compounddef':
        parents = elem.iterchildren(r'templateparamlist', r'requiresclause', r'initializer')
    for parent in parents:
        yield from parent.iter(r'type', r'defval', r'requiresclause', r'initializer')


def resolve_plain_type_references(compounddef, type_ids_by_name: dict, scope: str) -> bool:
    """Some doxygen versions (e.g. 1.15.0) emit a member's <type> as plain text even when it names a
    documented type, where earlier versions wrapped it in a <ref>. Re-link a bare, child-free <type> that
    resolves by C++-style scope lookup to a documented class/struct/union/concept, so the cross-reference
    is present regardless of doxygen version. Conservative: only a single (optionally-qualified) identifier
    is considered, never a compound type expression we can't safely resolve."""
    if not type_ids_by_name:
        return False
    changed = False
    class_parameters = template_parameter_names(compounddef)
    for member in compounddef.findall(r'sectiondef/memberdef'):
        type_elem = member.find(r'type')
        if type_elem is None or len(type_elem) or not type_elem.text:
            continue
        name = type_elem.text.strip()
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)*', name):
            continue
        refid = _resolve_name(name, type_ids_by_name, scope)
        if refid is None or name in class_parameters or name in template_parameter_names(member):
            continue
        type_elem.text = None
        ref = type_elem.makeelement(r'ref', {r'refid': refid, r'kindref': r'compound'})
        ref.text = name
        type_elem.append(ref)
        changed = True
    return changed


_MEMBER_ID = re.compile(r'(\w+)_1[a-z]{0,2}[0-9a-f]{32,}')


def _class_of_member(member_id: str, type_names_by_id: dict) -> tuple:
    """The (id, unqualified name) of the class that a member belongs to, or (None, None)."""
    m = _MEMBER_ID.fullmatch(member_id or r'')
    if not m or m[1] not in type_names_by_id:
        return (None, None)
    return (m[1], re.sub(r'<.*', r'', type_names_by_id[m[1]]).rpartition(r'::')[2].strip())


def fix_class_name_references(compounddef, type_names_by_id: dict) -> bool:
    """Doxygen 1.18.0 looks up the name of a class from inside the class, and finds the constructor. The
    signatures of the members then link to the constructor, or have no link. Link them to the class."""
    changed = False
    for member in compounddef.iterfind(r'sectiondef/memberdef'):
        member_class, class_name = _class_of_member(member.get(r'id'), type_names_by_id)
        for elem in _signature_parts(member):
            for ref in elem:
                if ref.get(r'kindref') != r'member':
                    continue
                refid, name = _class_of_member(ref.get(r'refid'), type_names_by_id)
                if refid is not None and (ref.text or r'').rpartition(r'::')[2].strip() == name:
                    ref.set(r'refid', refid)
                    ref.set(r'kindref', r'compound')
                    changed = True
            if member_class is not None and elem.tag in (r'type', r'requiresclause'):
                changed |= _link_plain_name(elem, class_name, member_class)
    return changed


def _link_plain_name(elem, name: str, refid: str) -> bool:
    """Link each occurrence of an unqualified name in the text of an element to a compound."""
    if name not in _inline_text(elem)[0]:
        return False
    pattern = re.compile(rf'(?<![\w:])(?<!template ){re.escape(name)}(?![\w:])')
    return _link_matches(elem, pattern, lambda m: {r'refid': refid, r'kindref': r'compound'})


class LinkTarget(typing.NamedTuple):
    is_concept: bool
    attributes: typing.Optional[dict]  # of the <ref>, None if there is no page to link to


_CPP_QUALIFIED_NAME = re.compile(
    rf'(?<![\w:])(?<!template )(?:(?<![>{_FIRST_REF_CHAR}-{_LAST_REF_CHAR}])::)?[a-zA-Z_]\w*(?:::[a-zA-Z_]\w*)*'
)
_BEFORE_RETURN_TYPE_CONSTRAINT = re.compile(r'(?:\}|\bnoexcept)\s*->\s*$')
_BEFORE_MEMBER_NAME = re.compile(r'(?:\.|->)\s*$')
_REQUIRES_PARAMETERS = re.compile(r'\brequires\s*\(((?:[^()]|\([^()]*\))*)\)\s*\{')
_PARAMETER_NAME = re.compile(
    rf'[\w>*&.{_FIRST_REF_CHAR}-{_LAST_REF_CHAR}]\s*\b([a-zA-Z_]\w*)\s*(?:\[[^\]]*\]\s*)?(?:,|$)'
)


def _requires_parameter_names(elem) -> set:
    """The names that the parameter lists of the requires-expressions in an element declare."""
    text, _ = _inline_text(elem)
    return {name for parameters in _REQUIRES_PARAMETERS.findall(text) for name in _PARAMETER_NAME.findall(parameters)}


def link_constraints(elem, targets: dict, scope: str, class_parameters: typing.AbstractSet[str] = frozenset()) -> bool:
    """Link the names in the constraints of a <compounddef> or <memberdef>. Doxygen only links some of the
    qualified names there (which ones depends on the version), and never an unqualified name of a concept.

    targets: qualified name -> LinkTarget
    class_parameters: names of the template parameters of the class that a <memberdef> is in
    """
    parameters = set()

    def find_target(m) -> typing.Optional[LinkTarget]:
        target = _resolve_name(m[0], targets, scope)
        if target is None or target.attributes is None:
            return None
        first_name = m[0].partition(r'::')[0]
        is_parameter = first_name in parameters | class_parameters | template_parameter_names(elem)
        return None if is_parameter else target

    def type_ref(m) -> typing.Optional[dict]:
        target = find_target(m)
        return target.attributes if target is not None and target.is_concept else None

    def expression_ref(m) -> typing.Optional[dict]:
        target = find_target(m)
        if target is None:
            return None
        before = m.string[: m.start()]
        if _BEFORE_RETURN_TYPE_CONSTRAINT.search(before):
            return target.attributes
        if _BEFORE_MEMBER_NAME.search(before):
            return None
        # in an expression, a concept without arguments is a parameter or variable with the same name
        if target.is_concept and not m.string[m.end() :].lstrip().startswith(r'<'):
            return None
        return target.attributes

    changed = False
    expression_tags = (r'requiresclause', r'initializer') if elem.get(r'kind') == r'concept' else (r'requiresclause',)
    for part in _signature_parts(elem):
        if part.tag != r'type' and part.tag not in expression_tags:
            continue
        is_type = part.tag == r'type'
        parameters = set() if is_type else _requires_parameter_names(part)
        changed |= _link_matches(part, _CPP_QUALIFIED_NAME, type_ref if is_type else expression_ref)
    return changed


def set_innerconcept_prot(compounddef) -> bool:
    """Normalise the prot attribute on <innerconcept> refs. Some doxygen versions emit them natively
    without prot while others (or poxy's own concept back-fill) tag them prot="public"; concepts at
    namespace scope are always public, so force it for convergence."""
    changed = False
    for tag in compounddef.findall(r'innerconcept'):
        if tag.get(r'prot') != r'public':
            tag.set(r'prot', r'public')
            changed = True
    return changed


def sort_inner_refs(compounddef) -> bool:
    """Sort inner(class|namespace|group|concept) references by their text, since Doxygen's ordering
    of these is not stable/sensible."""
    changed = False
    inners = [tag for tag in compounddef.iterchildren() if tag.tag.startswith(r'inner')]
    if inners:
        changed = True
        for tag in inners:
            compounddef.remove(tag)
        inners.sort(key=lambda tag: tag.text)
        for tag in inners:
            compounddef.append(tag)
    return changed


def normalize_section_titles(compounddef) -> bool:
    """
    m.css renders a section heading as plain text via html.escape(title.text). If the heading begins with
    inline markup (e.g. a `code` span) or is empty, title.text is None and m.css crashes; if inline markup
    appears mid-heading, m.css silently truncates the heading at the first child element.

    So flatten each rich section <title> to a single plain-text string. Inline code spans (<computeroutput>,
    i.e. markdown backticks) are preserved by wrapping their text in sentinels that survive m.css unscathed
    and are turned back into <code> in the HTML by the SectionTitleCodeSpans fixer; other inline markup is
    flattened to its text content. The <title> of a '@par' has the same problem.
    """
    changed = False
    for sect in compounddef.iter(r'sect1', r'sect2', r'sect3', r'sect4', r'sect5', r'sect6', r'simplesect'):
        title = sect.find(r'title')
        if title is None or (not len(title) and (title.text or sect.tag == r'simplesect')):
            continue
        parts = [title.text or r'']
        for child in title:
            content = ''.join(child.itertext())
            if child.tag == r'computeroutput':
                content = SECTION_TITLE_CODE_BEGIN + content + SECTION_TITLE_CODE_END
            parts += [content, child.tail or r'']
        text = ''.join(parts)
        if is_blank(text):
            text = r' '.join(image.get(r'alt') or r'' for image in title.iter(r'image'))
        for child in list(title):
            title.remove(child)
        # an empty string becomes None when m.css reads the file
        title.text = _ZERO_WIDTH_SPACE if is_blank(text) else text
        changed = True
    return changed


_SECTION_TAGS = (r'sect1', r'sect2', r'sect3', r'sect4', r'sect5', r'sect6')


def _normalize_sections(parent, depth: int) -> bool:
    changed = False
    i = 0
    while i < len(parent):
        section = parent[i]
        if section.tag not in _SECTION_TAGS:
            i += 1
            continue
        if section.find(r'title') is None and any(child.tag in _SECTION_TAGS for child in section):
            children = list(section)
            children[-1].tail = section.tail
            parent[i : i + 1] = children
            changed = True
            continue
        tag = _SECTION_TAGS[min(depth, len(_SECTION_TAGS) - 1)]
        changed |= section.tag != tag
        section.tag = tag
        changed |= _normalize_sections(section, depth + 1)
        i += 1
    return changed


def normalize_page_sections(compounddef) -> bool:
    """Remove the sections without a title that Doxygen puts around some headings of a page, and give each
    section the level of its depth. m.css shows a section without a title as an empty entry in the TOC.

    Doxygen does this if a heading skips a level, and in some versions for the headings below the title of a
    markdown page. Older versions emit a <sect2> or <sect3> that is not in a <sect1>."""
    description = compounddef.find(r'detaileddescription')
    return description is not None and _normalize_sections(description, 0)


def fix_nested_tableofcontents(compounddef) -> bool:
    """Flatten Doxygen's redundant <tableofcontents><tableofcontents>...</...></...> nesting on pages."""
    changed = False
    while True:
        tocs = compounddef.findall(r'tableofcontents')
        tocs = [t for t in tocs if len(t) == 1 and t[0].tag == r'tableofcontents']
        tocs = [t for t in tocs if t.getparent() is not None and t.getparent().tag != r'tableofcontents']
        if not tocs:
            break
        for toc in tocs:
            toc_parent = toc.getparent()
            toc_index = toc_parent.getchildren().index(toc)
            assert toc_index >= 0
            toc_child = toc[0]
            toc_parent.remove(toc)
            toc_parent.insert(toc_index, toc_child)
            changed = True
    return changed


def split_paragraphs_around_tables(compounddef) -> bool:
    """Give every <table> a <para> of its own. Most doxygen versions close the enclosing paragraph before
    a markdown table and open a fresh one for it, but 1.10.0 - 1.12.0 leave the table inline in the
    paragraph that preceded it."""
    changed = False
    for para in list(compounddef.iter(r'para')):
        parent = para.getparent()
        if parent is None or not any(child.tag == r'table' for child in para):
            continue

        segments = []
        text = para.text
        children = []
        for child in list(para):
            if child.tag != r'table':
                children.append(child)
                continue
            segments.append((text, children))
            text = child.tail
            child.tail = None
            segments.append((None, [child]))
            children = []
        segments.append((text, children))

        paras = []
        for seg_text, seg_children in segments:
            if not seg_children and not (seg_text or r'').strip():
                continue
            new_para = para.makeelement(r'para', {})
            new_para.text = seg_text
            for child in seg_children:
                new_para.append(child)
            if len(new_para):
                last = new_para[-1]
                if last.tail is not None and not last.tail.strip():
                    last.tail = None
            paras.append(new_para)

        index = parent.index(para)
        tail = para.tail
        parent.remove(para)
        for offset, new_para in enumerate(paras):
            new_para.tail = tail
            parent.insert(index + offset, new_para)
        changed = True
    return changed


def strip_toc_section_docs(compounddef) -> bool:
    """Drop the <docs> child doxygen 1.14+ adds to each <tocsect>. It just repeats the sibling <name>,
    and m.css reads only <name>/<reference> plus the nesting depth, so it is pure divergence."""
    changed = False
    for tocsect in compounddef.iter(r'tocsect'):
        for docs in tocsect.findall(r'docs'):
            tocsect.remove(docs)
            changed = True
    return changed


_LEADING_LIST_BULLET = re.compile(r'^\s*[-*+]\s+')
_LEADING_LIST_BLOCK_TAGS = (
    r'para',
    r'itemizedlist',
    r'orderedlist',
    r'simplesect',
    r'parameterlist',
    r'variablelist',
    r'table',
    r'programlisting',
    r'blockquote',
    r'verbatim',
    r'xrefsect',
)


def fix_leading_list_item(compounddef) -> bool:
    """Repair a markdown list whose first item shares the opening line of a block command, e.g.

        @see - @ref foo
             - @ref bar

    Doxygen only treats '-' as a list marker at the start of a line, so the first item is left inline as
    literal '- ...' text directly followed by an <itemizedlist> holding the rest. Fold that leading inline
    content into a new first <listitem> so the whole block renders as one list."""
    changed = False
    for para in list(compounddef.iter(r'para')):
        m = _LEADING_LIST_BULLET.match(para.text) if para.text else None
        if m is None:
            continue
        # the missed first item is the inline content up to the first <itemizedlist>; bail if a block
        # element gets in the way (then the leading bullet is something else, not a split-off list item)
        il = None
        for child in para:
            if child.tag == r'itemizedlist':
                il = child
                break
            if child.tag in _LEADING_LIST_BLOCK_TAGS:
                break
        if il is None:
            continue
        new_item = para.makeelement(r'listitem', {})
        new_para = para.makeelement(r'para', {})
        new_item.append(new_para)
        new_para.text = para.text[m.end() :] or None
        moved = []
        for child in list(para):
            if child is il:
                break
            para.remove(child)
            new_para.append(child)
            moved.append(child)
        # tidy trailing whitespace that used to sit between the first item and the list
        if moved:
            if moved[-1].tail and not moved[-1].tail.strip():
                moved[-1].tail = None
        elif new_para.text and not new_para.text.strip():
            new_para.text = None
        elif new_para.text:
            new_para.text = new_para.text.rstrip() or None
        para.text = None
        il.insert(0, new_item)
        changed = True
    return changed


def _list_after(block):
    """The markdown list that directly follows a block, in the same paragraph or at the start of the next one."""
    if not is_blank(block.tail):
        return None
    node = block.getnext()
    if node is None:
        para = block.getparent().getnext()
        if para is None or para.tag != r'para' or not is_blank(para.text) or not len(para):
            return None
        node = para[0]
    return node if node.tag in (r'itemizedlist', r'orderedlist') else None


def move_lists_into_empty_blocks(compounddef) -> bool:
    """Doxygen ends a '@see', '@note' etc. at a blank line. If a list comes after the blank line, the block is
    empty and the list is next to it. Move the list into the block."""
    changed = False
    for block in list(compounddef.iter(r'simplesect')):
        if len(block) != 1 or block[0].tag != r'para' or len(block[0]) or not is_blank(block[0].text):
            continue
        items = _list_after(block)
        if items is None:
            continue
        old_para = items.getparent()
        tail, items.tail = items.tail, None
        block[0].text = None
        block[0].append(items)
        if old_para is block.getparent():
            block.tail = tail
        elif len(old_para) or not is_blank(tail):
            old_para.text = tail
        else:
            old_para.getparent().remove(old_para)
        changed = True
    return changed


def strip_duplicated_ref_text(compounddef) -> bool:
    """Drop the copy of a <ref>'s own label that doxygen 1.17.0 leaves sitting in its tail. Only markdown
    in-page anchor links ('[text](#anchor)') are affected; '@ref' and cross-page links are not."""
    changed = False
    for ref in compounddef.iter(r'ref'):
        text = ref.text
        if not text or not ref.tail or not ref.tail.startswith(text):
            continue
        ref.tail = ref.tail[len(text) :] or None
        changed = True
    return changed


def restore_links(compounddef) -> bool:
    """Remove the sentinel that mdfilter.protect_links() puts before a link's destination."""
    changed = False
    for link in compounddef.iter(r'ulink'):
        url = link.get(r'url', r'')
        if url.startswith(SENTINEL_LINK):
            link.set(r'url', url[len(SENTINEL_LINK) :])
            changed = True
    return changed


def strip_table_cell_padding(compounddef) -> bool:
    """Trim the whitespace doxygen carries over from a markdown table's cell padding into <entry><para>.
    How much of it survives depends on the version (1.13.2 keeps one more space than 1.14.0 for the same
    '| option |' cell), and it renders as nothing either way."""
    changed = False
    for entry in compounddef.iter(r'entry'):
        for para in entry.findall(r'para'):
            if para.text and para.text != para.text.lstrip():
                para.text = para.text.lstrip() or None
                changed = True
            children = list(para)
            node, attr = (children[-1], r'tail') if children else (para, r'text')
            text = getattr(node, attr)
            if text and text != text.rstrip():
                setattr(node, attr, text.rstrip() or None)
                changed = True
    return changed


def strip_trailing_paragraph_linebreaks(compounddef) -> bool:
    """Drop a <linebreak/> sitting at the very end of a <para> (last child, whitespace-only tail). A line
    break immediately before the paragraph closes renders nothing, but doxygen 1.11.0 emits one at the end
    of a detailed description's final paragraph (e.g. after a trailing block command) where other versions
    do not, so strip it for convergence."""
    changed = False
    for para in list(compounddef.iter(r'para')):
        while len(para):
            last = para[-1]
            if last.tag != r'linebreak' or (last.tail and last.tail.strip()):
                break
            para.remove(last)
            changed = True
    return changed
