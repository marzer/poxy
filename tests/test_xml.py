#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the XML preprocessing stage (poxy.pipeline.xml and poxy.pipeline.documents).
"""

import re
import types
import typing

import pytest
from lxml import etree

from poxy import doxygen, xml_utils
from poxy.defaults import Defaults
from poxy.pipeline import xml
from poxy.pipeline.documents import Document, indent, load_documents, save_documents
from poxy.xml_utils import require


def _document(path, id: str, kind: str, body: str) -> Document:
    text = f'<doxygen><compounddef id="{id}" kind="{kind}">{body}</compounddef></doxygen>'
    return Document(path / f'{id}.xml', xml_utils.read(text))


def _context(**kwargs) -> typing.Any:
    return types.SimpleNamespace(verbose=lambda *_: None, sources=types.SimpleNamespace(extract_all=False), **kwargs)


# ----------------------------------------------------------------------------------------------------------------------
# whitespace
# ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'text',
    [
        '<para><computeroutput>a</computeroutput> <computeroutput>b</computeroutput> c</para>',
        '<para><bold>a</bold> <formula>$b$</formula></para>',
        '<para>H<subscript>2</subscript><bold>O</bold></para>',
        '<para>(<bold><ref refid="x">a</ref></bold>)</para>',
        '<title>a <ref refid="x">b</ref></title>',
        '<type><ref refid="x">a</ref> <ref refid="x">b</ref></type>',
        '<defval><ref refid="x">a</ref></defval>',
        '<requiresclause><ref refid="x">a</ref>&lt;T&gt;</requiresclause>',
    ],
)
def test_indent_does_not_change_the_whitespace_in_a_text(text):
    root = etree.fromstring(f'<a>{text}</a>')
    indent(root)
    assert etree.tostring(root, encoding='unicode') == f'<a>\n\t{text}\n</a>'


def test_indent_replaces_the_whitespace_between_the_other_elements():
    root = etree.fromstring(
        '<memberdef><type/>  <briefdescription>\n </briefdescription>\n\n<detaileddescription>'
        '<para>a <itemizedlist>\n<listitem><para>b</para>\n</listitem></itemizedlist>\n</para>'
        '<para><simplesect kind="see"><para>c</para></simplesect></para></detaileddescription></memberdef>'
    )
    indent(root)
    expected = '''
<memberdef>
    <type/>
    <briefdescription></briefdescription>
    <detaileddescription>
        <para>a <itemizedlist>
                <listitem>
                    <para>b</para>
                </listitem>
            </itemizedlist>
        </para>
        <para>
            <simplesect kind="see">
                <para>c</para>
            </simplesect>
        </para>
    </detaileddescription>
</memberdef>'''
    assert etree.tostring(root, encoding='unicode') == expected.strip().replace('    ', '\t')
    text = etree.tostring(root)
    indent(root)
    assert etree.tostring(root) == text


def test_indent_removes_the_whitespace_between_lines_of_code():
    line = '<codeline><highlight class="normal">a<sp/><sp/>b</highlight></codeline>'
    root = etree.fromstring(f'<para><programlisting>{line}\n{line}\n</programlisting></para>')
    indent(root)
    assert etree.tostring(root, encoding='unicode') == f'<para><programlisting>{line}{line}</programlisting></para>'


def test_a_saved_document_does_not_change_if_it_is_loaded_again(tmp_path):
    doc = _document(tmp_path, 'a', 'page', '<detaileddescription><para><bold>a</bold> b</para></detaileddescription>')
    save_documents({'a': doc})
    text = doc.path.read_text(encoding='utf-8')
    assert '<para><bold>a</bold> b</para>' in text
    save_documents(load_documents(tmp_path))
    assert doc.path.read_text(encoding='utf-8') == text


# ----------------------------------------------------------------------------------------------------------------------
# passes
# ----------------------------------------------------------------------------------------------------------------------


def test_a_define_in_a_heading_is_a_plain_name(tmp_path, monkeypatch):
    monkeypatch.setattr(doxygen, 'version', lambda: doxygen.REFERENCE_VERSION)
    title = '<title>#M and <computeroutput>#M</computeroutput></title>'
    documents = {
        'a_8h': _document(
            tmp_path, 'a_8h', 'file', '<memberdef kind="define" id="a_8h_1a1"><name>M</name></memberdef>'
        ),
        'p': _document(tmp_path, 'p', 'page', f'<detaileddescription><sect1>{title}</sect1></detaileddescription>'),
    }
    xml.resolve_define_refs(_context(), documents)
    compounddef = require(documents['p'].compounddef)
    xml.normalize_compound(compounddef, 'page', 'p', {}, {})
    heading = require(compounddef.findtext('.//title'))
    assert re.sub(r'poxysectiontitlecode(?:begin|end)', '`', heading) == 'M and `#M`'


@pytest.mark.parametrize('kind, tag', [('class', 'innerclass'), ('concept', 'innerconcept')])
@pytest.mark.parametrize('is_documented', [True, False])
def test_an_undocumented_namespace_with_a_documented_symbol_is_not_pruned(tmp_path, kind, tag, is_documented):
    brief = '<briefdescription><para>x</para></briefdescription>' if is_documented else '<briefdescription/>'
    documents = {
        'ns': _document(tmp_path, 'ns', 'namespace', f'<{tag} refid="ns_1_1a">ns::a</{tag}><briefdescription/>'),
        'ns_1_1a': _document(tmp_path, 'ns_1_1a', kind, brief),
    }
    xml.relax_undocumented_pruning(_context(), documents)
    descriptions = {id: len(require(doc.root.find('compounddef/briefdescription'))) for id, doc in documents.items()}
    assert descriptions == {'ns': is_documented, 'ns_1_1a': is_documented}


def test_the_references_to_an_inline_namespace_are_marked(tmp_path):
    inner = '<innernamespace refid="namespacens_1_1a">ns::a</innernamespace>'
    documents = {
        'namespacens': _document(
            tmp_path,
            'namespacens',
            'namespace',
            f'{inner}<innernamespace refid="namespacens_1_1b">ns::b</innernamespace>',
        ),
        'namespacens_1_1a': _document(tmp_path, 'namespacens_1_1a', 'namespace', ''),
        'a_8h': _document(tmp_path, 'a_8h', 'file', inner),
    }
    xml.mark_inline_namespaces(_context(inline_namespaces={'ns::a', 'not::documented'}), documents)
    marked = [
        elem.get('refid') or elem.get('id') for doc in documents.values() for elem in doc.root.iterfind('.//*[@inline]')
    ]
    assert marked == ['namespacens_1_1a'] * 3


def test_an_anchor_with_the_prefix_of_a_markdown_file_is_not_removed():
    root = xml_utils.read(
        '<doxygen><compounddef kind="page"><detaileddescription>'
        '<para><anchor id="p_1md_docs_2my__page"/></para><para><anchor id="p_1md_docs_my_page"/></para>'
        '<para><anchor id="p_1md_syntax"/>a</para>'
        '</detaileddescription><location file="docs/my_page.md"/></compounddef></doxygen>'
    )
    assert xml.strip_markdown_file_anchors(root) is True
    assert [anchor.get('id') for anchor in root.iter('anchor')] == ['p_1md_syntax']


# ----------------------------------------------------------------------------------------------------------------------
# names
# ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'text',
    [
        '<tagfile><compound kind="namespace"><name>ns</name><class kind="struct">ns::s</class>'
        '<member kind="enumeration"><name>e</name><anchor>a1</anchor>'
        '<enumvalue anchor="a1a2">x</enumvalue><enumvalue anchor="a1a3">y</enumvalue></member>'
        '<member kind="function"><name>f</name></member></compound>'
        '<compound kind="struct"><name>ns::s</name></compound></tagfile>',
        '<doxygenindex><compound kind="namespace" refid="ns"><name>ns</name>'
        '<member kind="enum" refid="ns_1e"><name>e</name></member>'
        '<member kind="enumvalue" refid="ns_1e-x"><name>x</name></member>'
        '<member kind="enumvalue" refid="ns_1e-y"><name>y</name></member>'
        '<member kind="function" refid="ns_1a4"><name>f</name></member></compound>'
        '<compound kind="struct" refid="ns_1_1s"><name>ns::s</name></compound></doxygenindex>',
    ],
    ids=['tagfile', 'index'],
)
def test_collect_names(text):
    names = {k: set() for k in ('namespaces', 'types', 'enums', 'functions', 'macros')}
    xml.collect_names(etree.fromstring(text), names)
    assert names == {
        'namespaces': {'ns'},
        'types': {'ns::e', 'ns::s'},
        'enums': {'ns::e::x', 'ns::e::y'},
        'functions': {'ns::f'},
        'macros': set(),
    }


def test_symbol_names():
    index = etree.fromstring(
        '<doxygenindex><compound kind="class"><name>ns::Container</name>'
        '<member kind="function"><name>size</name></member></compound>'
        '<compound kind="class"><name>ns::hash&lt; T &gt;</name></compound>'
        '<compound kind="page"><name>Allocator</name></compound>'
        '<compound kind="file"><name>a.h</name><member kind="define"><name>M</name></member></compound></doxygenindex>'
    )
    assert xml.symbol_names(index) == {'Container', 'size', 'M'}


def test_the_default_autolinks_of_the_symbols_of_the_project_are_dropped():
    defaults = tuple(Defaults.autolinks.items())
    user = (('Containers?', 'mine.html'), ('my_type', 'my_type.html'))
    links = xml.drop_hidden_autolinks((*user, *defaults), {'Container', 'my_type', 'size_t', 'string', 'a'})
    dropped = [pattern for pattern, _ in (*user, *defaults) if pattern not in dict(links)]
    assert links[:2] == user
    assert dropped == [r'(?:std::)?size_t']
    assert len(links) == len(user) + len(defaults) - 2
    assert xml.drop_hidden_autolinks(defaults, set()) == defaults
    assert xml.drop_hidden_autolinks(user, {'my_type'}) == user
