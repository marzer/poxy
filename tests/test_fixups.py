#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the individual Doxygen-XML quirk fixes (poxy.pipeline.fixups).

These exercise each fix in isolation on small XML fragments, so the fixes are protected even though
the end-to-end snapshot project doesn't trigger every one of them.
"""

import pytest
from lxml import etree

from poxy.mdfilter import SENTINEL_LINK
from poxy.pipeline import fixups
from poxy.xml_utils import require


def E(xml: str):
    return etree.fromstring(xml)


def test_restore_links():
    cd = E(f'<para><ulink url="{SENTINEL_LINK}/a">x</ulink><ulink url="https://example.com">y</ulink></para>')
    assert fixups.restore_links(cd) is True
    assert [link.get('url') for link in cd] == ['/a', 'https://example.com']
    assert fixups.restore_links(cd) is False


def test_fix_trailing_return_void_auto_bug():
    # 'auto f() -> int' should move the trailing return type into <type> (mosra/m.css#94)
    cd = E(
        '<sectiondef><memberdef kind="function">'
        '<type>auto</type><argsstring>() -&gt; int</argsstring><name>f</name>'
        '</memberdef></sectiondef>'
    )
    assert fixups.fix_trailing_return_types(cd) is True
    m = require(cd.find('memberdef'))
    assert require(m.find('type')).text == 'int'
    assert require(m.find('argsstring')).text == '()'


def test_fix_trailing_return_collapses_qualified_spacing():
    cd = E(
        '<sectiondef><memberdef kind="function">'
        '<type>auto</type><argsstring>() -&gt; std :: vector&lt; int &gt;</argsstring><name>f</name>'
        '</memberdef></sectiondef>'
    )
    assert fixups.fix_trailing_return_types(cd) is True
    assert require(require(cd.find('memberdef')).find('type')).text == 'std::vector<int>'


@pytest.mark.parametrize(
    'args, expected_args, expected_type',
    [
        ('() -> T', '()', 'T'),
        ('() const -> int=0', '() const=0', 'int'),
        ('() const -> int override', '() const override', 'int'),
        ('() const noexcept -> std::pair< int, float > final', '() const noexcept final', 'std::pair<int, float>'),
        ('(int x=p->y) -> T', '(int x=p->y)', 'T'),
        ('() -> std::function< void(int)>', '()', 'std::function<void(int)>'),
        ('(const x &) -> x &=default', '(const x &)=default', 'x&'),
        ('(Ts... v) -> std::common_type_t< Ts... >', '(Ts... v)', 'std::common_type_t<Ts...>'),
        ('() &&-> T &&', '() &&', 'T&&'),
        ("(char open='(') -> int", "(char open='(')", 'int'),
        ('(view end=")", view arrow="->") -> int', '(view end=")", view arrow="->")', 'int'),
        ('() -> std::vector< int > const &', '()', 'std::vector<int> const&'),
        ('() -> T * const', '()', 'T* const'),
    ],
)
def test_a_trailing_return_type_is_the_type(args, expected_args, expected_type):
    section = etree.Element('sectiondef')
    member = etree.SubElement(section, 'memberdef', {'kind': 'function'})
    etree.SubElement(member, 'type').text = 'auto'
    etree.SubElement(member, 'argsstring').text = args
    assert fixups.fix_trailing_return_types(section) is True
    assert (member.findtext('argsstring'), member.findtext('type')) == (expected_args, expected_type)


@pytest.mark.parametrize(
    'suffix, expected_args',
    [('=default', '(int)=default'), (' final', '(int) final'), (' override=0', '(int) override=0')],
)
def test_a_suffix_in_the_type_moves_to_the_arguments(suffix, expected_args):
    cd = E(
        f'<sectiondef><memberdef kind="function"><type><ref refid="x">derived</ref> &amp;{suffix}</type>'
        '<argsstring>(int)</argsstring></memberdef></sectiondef>'
    )
    assert fixups.fix_trailing_return_types(cd) is True
    assert _inner_xml(cd, 'memberdef/type') == '<ref refid="x">derived</ref> &amp;'
    assert cd.findtext('memberdef/argsstring') == expected_args


def test_fix_trailing_return_redundant_auto():
    # 'auto foo() -> auto' redundancy (marzer/poxy#26)
    cd = E(
        '<sectiondef><memberdef kind="function">'
        '<type>auto</type><argsstring>()</argsstring><name>f</name>'
        '</memberdef></sectiondef>'
    )
    assert fixups.fix_trailing_return_types(cd) is True
    assert require(require(cd.find('memberdef')).find('type')).text == fixups.DEDUCED_AUTO_RETURN_TYPE


def test_fix_trailing_return_ignores_decltype():
    cd = E(
        '<sectiondef><memberdef kind="function">'
        '<type>auto</type><argsstring>() -&gt; decltype(x)</argsstring><name>f</name>'
        '</memberdef></sectiondef>'
    )
    assert fixups.fix_trailing_return_types(cd) is False


def test_fix_trailing_return_also_rewrites_definition():
    # older doxygen leaves the trailing return as 'auto' in <definition> too; it must converge to the type
    cd = E(
        '<sectiondef><memberdef kind="function">'
        '<type>auto</type><argsstring>() -&gt; int</argsstring>'
        '<definition>auto test::f</definition><name>f</name>'
        '</memberdef></sectiondef>'
    )
    assert fixups.fix_trailing_return_types(cd) is True
    m = require(cd.find('memberdef'))
    assert require(m.find('type')).text == 'int'
    assert require(m.find('definition')).text == 'int test::f'


# ----------------------------------------------------------------------------------------------------------------------
# normalize_member_definitions (older-doxygen <definition>/<location> string quirks)
# ----------------------------------------------------------------------------------------------------------------------


def test_normalize_definition_strips_leading_constexpr():
    cd = E(
        '<sectiondef><memberdef kind="variable" constexpr="yes">'
        '<definition>constexpr bool test::v</definition><name>v</name></memberdef></sectiondef>'
    )
    assert fixups.normalize_member_definitions(cd) is True
    assert require(require(cd.find('memberdef')).find('definition')).text == 'bool test::v'


def test_normalize_definition_keeps_static_constexpr():
    # 'static constexpr' is kept by newer doxygen (constexpr is not leading), so leave it untouched
    cd = E(
        '<sectiondef><memberdef kind="function" static="yes" constexpr="yes">'
        '<definition>static constexpr int test::f</definition><name>f</name></memberdef></sectiondef>'
    )
    assert fixups.normalize_member_definitions(cd) is False
    assert require(require(cd.find('memberdef')).find('definition')).text == 'static constexpr int test::f'


@pytest.mark.parametrize(
    'definition',
    (
        'using test::a = typedef int',  # <=1.9.x
        'using test::a =  int',  # 1.14/1.15 (stray double space)
        'using test::a = int',  # 1.16+ (already clean)
    ),
)
def test_normalize_definition_collapses_using_alias_to_clean_form(definition):
    cd = E(
        f'<sectiondef><memberdef kind="typedef">'
        f'<definition>{definition}</definition><name>a</name></memberdef></sectiondef>'
    )
    fixups.normalize_member_definitions(cd)
    assert require(require(cd.find('memberdef')).find('definition')).text == 'using test::a = int'


def test_normalize_location_bodyend_minus_one():
    cd = E(
        '<sectiondef><memberdef kind="variable"><name>v</name>'
        '<location file="x.h" bodystart="135" bodyend="-1"/></memberdef></sectiondef>'
    )
    assert fixups.normalize_member_definitions(cd) is True
    assert require(require(cd.find('memberdef')).find('location')).get('bodyend') == '135'


# ----------------------------------------------------------------------------------------------------------------------
# concepts
# ----------------------------------------------------------------------------------------------------------------------


def _concept(body: str, params='<param><type>typename T</type></param>', name='ns::c'):
    return E(
        f'<compounddef id="conceptns_1_1c" kind="concept"><compoundname>{name}</compoundname>'
        f'<templateparamlist>{params}</templateparamlist><initializer>template&lt;typename T&gt;\n'
        f'concept <ref refid="conceptns_1_1c" kindref="compound">{name}</ref> =  {body}</initializer></compounddef>'
    )


def _inner_xml(elem, path: str) -> str:
    elem = require(elem.find(path))
    return (elem.text or '') + ''.join(etree.tostring(child, encoding='unicode') for child in elem)


def _definition_of(cd) -> str:
    assert fixups.normalize_concept_definition(cd) is True
    return _inner_xml(cd, 'initializer')


def test_the_definition_of_a_concept_is_a_complete_declaration():
    # the header line of doxygen is wrong if a parameter has a default: 'typename U double'
    cd = _concept(
        'true    ',
        params='<param><type>typename T</type></param>'
        '<param><type>typename U</type><defval>double</defval></param>'
        '<param><type>unsigned</type><declname>N</declname><defval>1</defval></param>'
        '<param><type>typename...</type></param>',
    )
    assert (
        _definition_of(cd)
        == 'template <typename T, typename U = double, unsigned N = 1, typename...>\nconcept c = true;'
    )


@pytest.mark.parametrize(
    'body',
    [
        # before 1.16
        'requires(T t) {\n\t\t\n\t\tt.x; \n\t\t{ t.f("// a") } -&gt; <ref refid="r">d</ref>;\n\n\t}    ',
        # 1.16+
        'requires(T t) {\n\t\t// don\'t\n\t\tt.x; /* a ; } */\n\t\t{ t.f("// a") } -&gt; <ref refid="r">d</ref>;\n\t\t/* on\n\t\ttwo lines */\n\t}',
    ],
    ids=['without comments', 'with comments'],
)
def test_the_definition_of_a_concept_has_no_comments_in_any_version(body):
    assert _definition_of(_concept(body)) == (
        'template <typename T>\nconcept c = requires(T t) {\n    t.x;\n    { t.f("// a") } -> <ref refid="r">d</ref>;\n};'
    )


@pytest.mark.parametrize(
    'body, expected',
    [
        ('a&lt;T&gt; \n\t\t\t&amp;&amp; b&lt;T&gt;', 'a<T>\n    && b<T>'),
        ('\n\t\ta&lt;T&gt;\n\t\t|| b&lt;T&gt;', 'a<T>\n    || b<T>'),
        (
            'a&lt;T&gt;\n        &amp;&amp; requires(T t) {\n               t.x;\n           }',
            'a<T>\n    && requires(T t) {\n           t.x;\n       }',
        ),
        ('(a&lt;T&gt;\n\t\t|| b&lt;T&gt;\n\t)', '(a<T>\n    || b<T>\n)'),
        ("(sizeof(T) == 1'000) || T{} == '\"' /* x */", "(sizeof(T) == 1'000) || T{} == '\"'"),
        ('requires(T t)\n\t{\n\t\tt.x;\n\t}', 'requires(T t)\n{\n    t.x;\n}'),
    ],
)
def test_the_definition_of_a_concept_is_not_indented_like_the_source(body, expected):
    assert _definition_of(_concept(body)) == f'template <typename T>\nconcept c = {expected};'


def test_conceptparts_are_removed():
    cd = E('<compounddef kind="concept"><conceptparts><codepart line="1"/></conceptparts></compounddef>')
    assert fixups.normalize_concept_definition(cd) is True
    assert cd.find('conceptparts') is None


_LINK_TARGETS = {
    'ns::shape': fixups.LinkTarget(True, {'refid': 'S'}),
    'ns::inner::shape': fixups.LinkTarget(False, {'refid': 'class'}),
    'ns::hides::shape': fixups.LinkTarget(False, None),
    'ns::undocumented': fixups.LinkTarget(True, None),
    'ns::base': fixups.LinkTarget(False, {'refid': 'B'}),
    'std::same_as': fixups.LinkTarget(True, {'refid': 'std'}),
}


@pytest.mark.parametrize('path', ['type', 'param/type', 'templateparamlist/param/type'])
@pytest.mark.parametrize(
    'before, after',
    [
        ('shape', '<ref refid="S">shape</ref>'),
        ('const shape auto &', 'const <ref refid="S">shape</ref> auto &'),
        ('shape< int >... Ts', '<ref refid="S">shape</ref>< int >... Ts'),
        ('ns::shape auto', '<ref refid="S">ns::shape</ref> auto'),
        ('::ns::shape auto', '<ref refid="S">::ns::shape</ref> auto'),
        ('std::same_as< T > U', '<ref refid="std">std::same_as</ref>< T > U'),
        ('typename shapes', None),
        ('other::shape', None),
        ('::shape', None),
        ('undocumented T', None),
        ('base &', None),
    ],
)
def test_the_concepts_in_types_are_linked(path, before, after):
    member = etree.Element('memberdef')
    elem = member
    for tag in path.split('/'):
        elem = etree.SubElement(elem, tag)
    elem.text = before
    assert fixups.link_constraints(member, _LINK_TARGETS, 'ns::other') is (after is not None)
    assert _inner_xml(member, path).replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>') == after or before


@pytest.mark.parametrize(
    'scope, refid', [('ns', 'S'), ('ns::x< a::b >', 'S'), ('ns::inner', None), ('ns::hides', None)]
)
def test_the_innermost_scope_with_the_name_decides_if_a_type_is_a_concept(scope, refid):
    member = E('<memberdef><type>shape auto</type></memberdef>')
    fixups.link_constraints(member, _LINK_TARGETS, scope)
    ref = member.find('type/ref')
    assert (ref.get('refid') if ref is not None else None) == refid


@pytest.mark.parametrize(
    'before, after',
    [
        ('shape<T> && !shape<U>', '<ref refid="S">shape</ref><T> && !<ref refid="S">shape</ref><U>'),
        ('requires { { x } -> shape; }', 'requires { { x } -> <ref refid="S">shape</ref>; }'),
        ('requires { { x } noexcept -> shape; }', 'requires { { x } noexcept -> <ref refid="S">shape</ref>; }'),
        ('std::derived_from<T, base>', 'std::derived_from<T, <ref refid="B">base</ref>>'),
        ('requires(T shape) { shape.x; }', None),
        ('requires { t.shape<int>(); }', None),
        ('requires { t->shape<int>(); }', None),
        ('T::shape<int>', None),
        ('T::template shape<int>', None),
        ('list<T>::shape<int>', None),
        ('requires(T a, const base& b) { a.x(b); }', 'requires(T a, const <ref refid="B">base</ref>& b) { a.x(b); }'),
        ('requires(T a, T&& base) { base.x(); }', None),
        ('requires(T base, void (*f)(int)) { f(base); }', None),
        ('requires(T base) { x; } && y<base>', None),
    ],
)
def test_the_concepts_and_classes_in_constraints_are_linked(before, after):
    for kind, path in (('function', 'requiresclause'), ('concept', 'initializer')):
        elem = etree.Element('x', {'kind': kind})
        etree.SubElement(elem, path).text = before
        assert fixups.link_constraints(elem, _LINK_TARGETS, 'ns') is (after is not None)
        text = _inner_xml(elem, path).replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
        assert text == (after or before)


@pytest.mark.parametrize(
    'param',
    [
        '<type>typename base</type>',
        '<type>typename... base</type>',
        '<type>typename</type><declname>base</declname>',
        '<type><ref refid="S">shape</ref> base</type>',
    ],
)
@pytest.mark.parametrize('constraint', ['x&lt;base&gt;', 'x&lt;typename base::type&gt;'])
def test_a_template_parameter_with_the_name_of_a_class_is_not_linked(param, constraint):
    template = f'<templateparamlist><param>{param}</param></templateparamlist>'
    requires = f'<requiresclause>{constraint}</requiresclause>'
    member = E(f'<memberdef>{template}{requires}</memberdef>')
    assert fixups.link_constraints(member, _LINK_TARGETS, 'ns') is False
    # the parameter of the class around the member
    class_parameters = fixups.template_parameter_names(E(f'<compounddef>{template}</compounddef>'))
    assert class_parameters == {'base'}
    assert fixups.link_constraints(E(f'<memberdef>{requires}</memberdef>'), _LINK_TARGETS, 'ns') is (
        '::' not in constraint
    )
    assert (
        fixups.link_constraints(E(f'<memberdef>{requires}</memberdef>'), _LINK_TARGETS, 'ns', class_parameters) is False
    )


def test_the_constraints_of_a_compound_do_not_include_its_members():
    cd = _member_type_only('<memberdef><type>shape auto</type></memberdef>')
    assert fixups.link_constraints(cd, _LINK_TARGETS, 'ns') is False


def test_the_links_from_doxygen_in_constraints_do_not_change():
    xml = '<requiresclause><ref refid="S">shape</ref>&lt;T&gt; &amp;&amp; <ref refid="x">y</ref>::shape&lt;T&gt;</requiresclause>'
    member = E(f'<memberdef>{xml}</memberdef>')
    assert fixups.link_constraints(member, _LINK_TARGETS, 'ns') is False
    assert etree.tostring(member, encoding='unicode') == f'<memberdef>{xml}</memberdef>'


def test_add_concept_includes_backfills_after_compoundname():
    cd = E('<compounddef kind="concept"><compoundname>test::nested::c</compoundname><templateparamlist/></compounddef>')
    template = E('<includes local="no">code.h</includes>')
    assert fixups.add_concept_includes(cd, template) is True
    kids = [child.tag for child in cd]
    assert kids == ['compoundname', 'includes', 'templateparamlist']
    inc = require(cd.find('includes'))
    assert inc.text == 'code.h' and inc.get('local') == 'no'


def test_add_concept_includes_noop_when_already_present():
    cd = E(
        '<compounddef kind="concept"><compoundname>c</compoundname><includes local="no">a.h</includes></compounddef>'
    )
    assert fixups.add_concept_includes(cd, E('<includes local="no">other.h</includes>')) is False
    assert require(cd.find('includes')).text == 'a.h'


# ----------------------------------------------------------------------------------------------------------------------
# resolve_plain_type_references (re-link a plain-text <type> some doxygen versions stopped cross-referencing)
# ----------------------------------------------------------------------------------------------------------------------


def _member_type_only(xml: str):
    return E(f'<compounddef><sectiondef>{xml}</sectiondef></compounddef>')


def test_resolve_plain_type_links_by_scope():
    # 'struct_1' in scope 'test::class_1' must resolve to the namespace-level 'test::struct_1'
    cd = _member_type_only('<memberdef kind="function"><type>struct_1</type><name>f</name></memberdef>')
    ids = {'test::struct_1': 'structtest_1_1struct__1'}
    assert fixups.resolve_plain_type_references(cd, ids, 'test::class_1') is True
    ref = cd.find('.//type/ref')
    assert ref is not None
    assert ref.text == 'struct_1'
    assert ref.get('refid') == 'structtest_1_1struct__1'
    assert ref.get('kindref') == 'compound'


def test_resolve_plain_type_skips_a_template_parameter():
    template = '<templateparamlist><param><type>typename {}</type></param></templateparamlist>'
    cd = E(
        f'<compounddef>{template.format("a")}<sectiondef><memberdef>{template.format("b")}<type>a</type></memberdef>'
        f'<memberdef>{template.format("b")}<type>b</type></memberdef></sectiondef></compounddef>'
    )
    assert fixups.resolve_plain_type_references(cd, {'ns::a': 'x', 'ns::b': 'y'}, 'ns::c') is False


def test_resolve_plain_type_skips_already_linked():
    cd = _member_type_only(
        '<memberdef kind="function"><type><ref refid="x">struct_1</ref></type><name>f</name></memberdef>'
    )
    assert fixups.resolve_plain_type_references(cd, {'test::struct_1': 'x'}, 'test') is False


def test_resolve_plain_type_skips_unknown_type():
    cd = _member_type_only('<memberdef kind="function"><type>int</type><name>f</name></memberdef>')
    assert fixups.resolve_plain_type_references(cd, {'test::struct_1': 'x'}, 'test') is False
    assert require(cd.find('.//type')).text == 'int'


def test_resolve_plain_type_skips_compound_expressions():
    # only a bare identifier is safe to resolve; 'const struct_1&' must be left alone
    cd = _member_type_only('<memberdef kind="function"><type>const struct_1&amp;</type><name>f</name></memberdef>')
    assert fixups.resolve_plain_type_references(cd, {'struct_1': 'x'}, 'test') is False


_BOX = 'classns_1_1box'
_BOX_MEMBER = f'{_BOX}_1a{"0" * 32}'
_BOX_NAMES = {_BOX: 'ns::box< T >'}


@pytest.mark.parametrize('path', ['type', 'initializer', 'param/type', 'param/defval', 'templateparamlist/param/type'])
@pytest.mark.parametrize('text', ['box', 'ns::box'])
def test_a_link_to_a_constructor_in_a_signature_becomes_a_link_to_the_class(path, text):
    parents = path.split('/')
    xml = f'const <ref refid="{_BOX_MEMBER}" kindref="member">{text}</ref> &amp;'
    for tag in reversed(parents):
        xml = f'<{tag}>{xml}</{tag}>'
    cd = _member_type_only(f'<memberdef kind="function" id="group__g_1ga{"1" * 32}">{xml}</memberdef>')
    assert fixups.fix_class_name_references(cd, _BOX_NAMES) is True
    ref = require(cd.find(f'.//{path}/ref'))
    assert (ref.get('refid'), ref.get('kindref'), ref.text, ref.tail) == (_BOX, 'compound', text, ' &')


def test_a_plain_class_name_in_the_types_of_its_members_links_to_the_class():
    cd = _member_type_only(
        f'<memberdef kind="function" id="{_BOX_MEMBER}"><type/>'
        '<param><type>const box &amp;</type></param>'
        '<param><type>map&lt; box, <ref refid="x" kindref="compound">y</ref>, box &gt; my_box other::box</type></param>'
        '<param><type>typename T::template box&lt; int &gt;</type></param>'
        '</memberdef>'
    )
    assert fixups.fix_class_name_references(cd, _BOX_NAMES) is True
    first, second, third = cd.findall('.//param/type')
    assert not len(third)
    assert etree.tostring(first, encoding='unicode') == (
        f'<type>const <ref refid="{_BOX}" kindref="compound">box</ref> &amp;</type>'
    )
    assert [(ref.get('refid'), ref.text) for ref in second] == [(_BOX, 'box'), ('x', 'y'), (_BOX, 'box')]
    assert etree.tostring(second, encoding='unicode', method='text') == 'map< box, y, box > my_box other::box'
    assert fixups.fix_class_name_references(cd, _BOX_NAMES) is False


def test_a_type_that_links_to_another_member_is_not_changed():
    cd = _member_type_only(
        f'<memberdef kind="function" id="{_BOX_MEMBER}">'
        f'<type><ref refid="{_BOX_MEMBER}" kindref="member">size_type</ref></type></memberdef>'
    )
    assert fixups.fix_class_name_references(cd, _BOX_NAMES) is False


def test_fix_leaked_keywords_promotes_constexpr():
    cd = E('<sectiondef><memberdef kind="function"><type>constexpr void</type><name>f</name></memberdef></sectiondef>')
    assert fixups.fix_leaked_keywords(cd) is True
    m = require(cd.find('memberdef'))
    assert require(m.find('type')).text == 'void'
    assert m.get('constexpr') == 'yes'


def test_fix_leaked_keywords_friend_variable_kept_as_type():
    # a 'friend' variable with nothing left becomes type 'friend' rather than empty
    cd = E('<sectiondef><memberdef kind="variable"><type>friend</type><name>f</name></memberdef></sectiondef>')
    assert fixups.fix_leaked_keywords(cd) is True
    assert require(require(cd.find('memberdef')).find('type')).text == 'friend'


@pytest.mark.parametrize('text,attr', [('std::vector static', 'static'), ('int constexpr', 'constexpr')])
def test_fix_leaked_keywords_strips_a_trailing_keyword(text, attr):
    cd = E(f'<sectiondef><memberdef kind="variable"><type>{text}</type><name>v</name></memberdef></sectiondef>')
    assert fixups.fix_leaked_keywords(cd) is True
    m = require(cd.find('memberdef'))
    assert require(m.find('type')).text == text.rsplit(' ', 1)[0]
    assert m.get(attr) == 'yes'


@pytest.mark.parametrize(
    'before, after, attributes',
    [
        ('static const <ref>a</ref> &amp;', 'const <ref>a</ref> &amp;', {'static'}),
        ('constexpr map&lt; int, <ref>a</ref> &gt;', 'map< int, <ref>a</ref> &gt;', {'constexpr'}),
        ('inline constinit <ref>a</ref>', '<ref>a</ref>', {'inline', 'constinit'}),
        ('<ref>a</ref> constexpr', '<ref>a</ref>', {'constexpr'}),
        ('<ref>a</ref> const static', '<ref>a</ref> const', {'static'}),
        ('static_vector&lt; <ref>a</ref> &gt; static', 'static_vector< <ref>a</ref> &gt;', {'static'}),
        ('friend const <ref>a</ref> &amp;', 'const <ref>a</ref> &amp;', set()),
    ],
)
def test_fix_leaked_keywords_next_to_a_link(before, after, attributes):
    cd = E(f'<sectiondef><memberdef kind="variable"><type>{before}</type></memberdef></sectiondef>')
    assert fixups.fix_leaked_keywords(cd) is True
    assert _inner_xml(cd, 'memberdef/type') == after
    assert dict(require(cd.find('memberdef')).attrib) == {'kind': 'variable', **dict.fromkeys(attributes, 'yes')}


@pytest.mark.parametrize('type', ['<ref>a</ref>', 'static_vector', 'const <ref>a</ref> inlined', ''])
def test_fix_leaked_keywords_does_not_change_other_types(type):
    cd = E(f'<sectiondef><memberdef kind="function"><type>{type}</type></memberdef></sectiondef>')
    assert fixups.fix_leaked_keywords(cd) is False
    assert _inner_xml(cd, 'memberdef/type') == type


def test_fix_programlisting_strips_both_escapings_of_a_zero_width_joiner():
    cd = E(
        '<d><programlisting><codeline><highlight class="normal">'
        'a&amp;amp;zwj;b &amp;zwj;c<sp/>d&amp;amp;zwj;e'
        '</highlight></codeline></programlisting></d>'
    )
    assert fixups.fix_programlisting(cd) is True
    assert ''.join(str(t) for t in cd.itertext()) == 'ab cde'


def test_remove_duplicate_members():
    cd = E(
        '<sectiondef>'
        '<memberdef kind="function" id="a"><name>a</name></memberdef>'
        '<memberdef kind="function" id="a"><name>a</name></memberdef>'
        '<memberdef kind="function" id="b"><name>b</name></memberdef>'
        '</sectiondef>'
    )
    assert fixups.remove_duplicate_members(cd) is True
    assert [m.get('id') for m in cd.findall('memberdef')] == ['a', 'b']


def test_resort_members_groups_by_kind():
    cd = E(
        '<sectiondef>'
        '<memberdef kind="function" static="no"><name>z</name></memberdef>'
        '<memberdef kind="define"><name>a</name></memberdef>'
        '<memberdef kind="typedef"><name>m</name></memberdef>'
        '</sectiondef>'
    )
    assert fixups.resort_members(cd, 'namespace') is True
    assert [m.get('kind') for m in cd.findall('memberdef')] == ['define', 'typedef', 'function']


def test_resort_members_sorts_within_group_by_name():
    cd = E(
        '<sectiondef>'
        '<memberdef kind="function" static="no"><name>zebra</name></memberdef>'
        '<memberdef kind="function" static="no"><name>apple</name></memberdef>'
        '</sectiondef>'
    )
    assert fixups.resort_members(cd, 'namespace') is True
    assert [require(m.find('name')).text for m in cd.findall('memberdef')] == ['apple', 'zebra']


def test_sort_inner_refs():
    cd = E('<compounddef><innerclass refid="2">B</innerclass><innerclass refid="1">A</innerclass></compounddef>')
    assert fixups.sort_inner_refs(cd) is True
    assert [e.text for e in cd.findall('innerclass')] == ['A', 'B']


def test_merge_userdefined_sections_with_shared_header():
    cd = E(
        '<compounddef>'
        '<sectiondef kind="user-defined"><header>H</header>'
        '<memberdef kind="function" id="a"><name>a</name></memberdef></sectiondef>'
        '<sectiondef kind="user-defined"><header>H</header>'
        '<memberdef kind="function" id="b"><name>b</name></memberdef></sectiondef>'
        '</compounddef>'
    )
    assert fixups.merge_userdefined_sections(cd) is True
    sections = cd.findall('sectiondef')
    assert len(sections) == 1
    assert [m.get('id') for m in sections[0].findall('memberdef')] == ['a', 'b']


@pytest.mark.parametrize(
    'first, second, merged',
    [
        ('', '<description><para>b</para></description>', ['b']),
        ('<description><para>a</para></description>', '<description><para>b</para></description>', ['a', 'b']),
        ('<description><para>a</para></description>', '', ['a']),
        ('', '<description/>', []),
    ],
)
def test_merge_userdefined_sections_merges_the_descriptions(first, second, merged):
    cd = E(
        f'<compounddef><sectiondef kind="user-defined"><header>H</header>{first}<memberdef id="a"/></sectiondef>'
        f'<sectiondef kind="user-defined"><header>H</header>{second}<memberdef id="b"/></sectiondef></compounddef>'
    )
    assert fixups.merge_userdefined_sections(cd) is True
    assert [para.text for para in cd.findall('sectiondef/description/para')] == merged
    assert len(cd.findall('sectiondef/description')) <= 1


def test_sort_userdefined_sections_by_header():
    cd = E(
        '<compounddef>'
        '<sectiondef kind="user-defined"><header>Zoo</header></sectiondef>'
        '<sectiondef kind="user-defined"><header>Ant</header></sectiondef>'
        '</compounddef>'
    )
    assert fixups.sort_userdefined_sections(cd) is True
    assert [require(s.find('header')).text for s in cd.findall('sectiondef')] == ['Ant', 'Zoo']


def test_sort_userdefined_sections_accepts_an_empty_header():
    cd = E(
        '<compounddef>'
        '<sectiondef kind="user-defined"><header>Zoo</header></sectiondef>'
        '<sectiondef kind="user-defined"><header/></sectiondef>'
        '</compounddef>'
    )
    assert fixups.sort_userdefined_sections(cd) is True
    assert [require(s.find('header')).text for s in cd.findall('sectiondef')] == [None, 'Zoo']


def test_fix_nested_tableofcontents_flattens():
    cd = E(
        '<compounddef><tableofcontents><tableofcontents><tocsect/></tableofcontents></tableofcontents></compounddef>'
    )
    assert fixups.fix_nested_tableofcontents(cd) is True
    tocs = cd.findall('tableofcontents')
    assert len(tocs) == 1
    assert [c.tag for c in tocs[0]] == ['tocsect']


def test_normalize_page_sections_removes_sections_without_a_title():
    # doxygen wraps each top-level H2 (when H1 became the page title) in a titleless <sect1>
    cd = E(
        '<compounddef kind="page"><detaileddescription>'
        '<para>preamble</para>'
        '<sect1 id="p_1autotoc_md1_1s1"><sect2 id="p_1autotoc_md1"><title>v1.0</title>'
        '<sect3 id="p_1autotoc_md2"><title>lib</title><para>x</para></sect3></sect2></sect1>'
        '<sect1 id="p_1autotoc_md3_1s1"><sect2 id="p_1autotoc_md3"><title>v0.9</title></sect2></sect1>'
        '</detaileddescription></compounddef>'
    )
    assert fixups.normalize_page_sections(cd) is True
    dd = require(cd.find('detaileddescription'))
    # the synthetic sect1 wrappers are gone; versions promoted to sect1, components to sect2
    assert [c.tag for c in dd] == ['para', 'sect1', 'sect1']
    versions = dd.findall('sect1')
    assert require(versions[0].find('title')).text == 'v1.0'
    assert versions[0].get('id') == 'p_1autotoc_md1'  # real heading id preserved
    assert require(versions[0].find('sect2/title')).text == 'lib'
    assert require(versions[1].find('title')).text == 'v0.9'


def test_normalize_page_sections_leaves_titled_sections_alone():
    cd = E(
        '<compounddef kind="page"><detaileddescription>'
        '<sect1 id="s"><title>Real Heading</title><sect2 id="s2"><title>Sub</title></sect2></sect1>'
        '</detaileddescription></compounddef>'
    )
    assert fixups.normalize_page_sections(cd) is False
    dd = require(cd.find('detaileddescription'))
    assert require(dd.find('sect1/title')).text == 'Real Heading'
    assert require(dd.find('sect1/sect2/title')).text == 'Sub'


@pytest.mark.parametrize(
    'sections',
    [
        '<sect2><title>a</title><sect4><title>b</title></sect4></sect2><sect1><title>c</title></sect1>',
        '<sect1><sect2><title>a</title><sect3><sect4><title>b</title></sect4></sect3></sect2></sect1>'
        '<sect1><title>c</title></sect1>',
        '<sect1><sect2><sect3><title>a</title><sect4><title>b</title></sect4></sect3></sect2></sect1>'
        '<sect1><title>c</title></sect1>',
    ],
)
def test_normalize_page_sections_with_skipped_levels(sections):
    cd = E(rf'<compounddef><detaileddescription>{sections}</detaileddescription></compounddef>')
    assert fixups.normalize_page_sections(cd) is True
    assert etree.tostring(require(cd.find('detaileddescription')), encoding='unicode') == (
        '<detaileddescription><sect1><title>a</title><sect2><title>b</title></sect2></sect1>'
        '<sect1><title>c</title></sect1></detaileddescription>'
    )


def _code(content):
    return fixups.SECTION_TITLE_CODE_BEGIN + content + fixups.SECTION_TITLE_CODE_END


def test_normalize_section_title_preserves_leading_code_span():
    # '## `code` heading' -> <title> starts with a child, .text is None (crashes m.css); the code span
    # must survive as a sentinel for later restoration to <code>
    cd = E(
        '<compounddef><detaileddescription><sect1><title>'
        '<computeroutput>python-client</computeroutput> ships a transport</title>'
        '<para>x</para></sect1></detaileddescription></compounddef>'
    )
    assert fixups.normalize_section_titles(cd) is True
    title = require(cd.find('.//sect1/title'))
    assert title.text == _code('python-client') + ' ships a transport'
    assert len(title) == 0


def test_normalize_section_title_preserves_midheading_code_span():
    # mid-heading markup that m.css would otherwise truncate at 'Why '
    cd = E(
        '<compounddef><detaileddescription><sect2><title>'
        'Why <computeroutput>RPCC</computeroutput>?</title></sect2></detaileddescription></compounddef>'
    )
    assert fixups.normalize_section_titles(cd) is True
    assert require(cd.find('.//sect2/title')).text == 'Why ' + _code('RPCC') + '?'


def test_normalize_section_title_flattens_other_markup():
    cd = E(
        '<compounddef><detaileddescription><sect1><title>'
        'A <emphasis>bold</emphasis> claim</title></sect1></detaileddescription></compounddef>'
    )
    assert fixups.normalize_section_titles(cd) is True
    assert require(cd.find('.//sect1/title')).text == 'A bold claim'


@pytest.mark.parametrize(
    'title, expected',
    [
        ('', '\u200b'),
        ('<image name="a.png"/>', '\u200b'),
        ('<image name="a.png" alt="logo"/>', 'logo'),
        ('<ulink url="x"><image name="a.png" alt="logo"/></ulink> <image name="b.png" alt="b"/>', 'logo b'),
        ('<image name="a.png" alt="logo"/> Name', ' Name'),
    ],
)
def test_a_section_title_without_text_is_still_a_text_after_it_is_saved(title, expected):
    cd = E(f'<compounddef><sect1><title>{title}</title></sect1></compounddef>')
    assert fixups.normalize_section_titles(cd) is True
    assert etree.fromstring(etree.tostring(cd)).findtext('sect1/title') == expected


@pytest.mark.parametrize(
    'title, expected', [('', ''), ('The <computeroutput>x</computeroutput> flag', f'The {_code("x")} flag')]
)
def test_the_title_of_a_par_is_a_plain_text(title, expected):
    cd = E(f'<compounddef><para><simplesect kind="par"><title>{title}</title></simplesect></para></compounddef>')
    assert fixups.normalize_section_titles(cd) is bool(title)
    assert cd.findtext('.//title') == expected


def test_normalize_leaves_plain_titles_untouched():
    cd = E(
        '<compounddef><detaileddescription><sect1><title>Plain heading</title>'
        '</sect1></detaileddescription></compounddef>'
    )
    assert fixups.normalize_section_titles(cd) is False
    assert require(cd.find('.//sect1/title')).text == 'Plain heading'


def test_section_title_code_span_sentinels_restored_to_code():
    # the post-HTML fixer turns the sentinels back into <code> (the other half of the round-trip)
    from poxy.fixers import SectionTitleCodeSpans

    text = 'Why ' + _code('RPCC') + '? and ' + _code('foo')
    # this fixer ignores context/path, so None is fine here
    assert SectionTitleCodeSpans()(None, text, None) == 'Why <code>RPCC</code>? and <code>foo</code>'  # type: ignore[arg-type]


def test_fix_programlisting_ascii_to_shell_session():
    cd = E('<compounddef><programlisting filename=".ascii"><codeline/></programlisting></compounddef>')
    assert fixups.fix_programlisting(cd) is True
    assert require(cd.find('programlisting')).get('filename') == '.shell-session'


def test_fix_programlisting_recovers_explicit_filetype():
    # doxygen drops an explicitly-set type into the first codeline as '{.cpp}'
    cd = E(
        '<compounddef><programlisting>'
        '<codeline><highlight>{.cpp}</highlight></codeline>'
        '<codeline><highlight>int x;</highlight></codeline>'
        '</programlisting></compounddef>'
    )
    assert fixups.fix_programlisting(cd) is True
    pl = require(cd.find('programlisting'))
    assert pl.get('filename') == '.cpp'
    assert len(pl.findall('codeline')) == 1


def _reconstruct_code(codeline) -> str:
    # mirror m.css's text reconstruction (documentation/doxygen.py): concatenate highlight text,
    # <sp/> as a space, <ref> text, and every tail in document order
    code = ''
    for tag in codeline.findall('highlight'):
        if tag.text:
            code += tag.text
        for token in tag:
            code += ' ' if token.tag == 'sp' else (token.text or '')
            if token.tail:
                code += token.tail
        if tag.tail:
            code += tag.tail
    return code


def test_collapse_codeline_highlights_merges_to_single_normal_span():
    cd = E(
        '<compounddef><programlisting filename=".cpp"><codeline>'
        '<highlight class="keyword">using<sp/></highlight>'
        '<highlight class="normal">x<sp/>=<sp/>int;</highlight>'
        '</codeline></programlisting></compounddef>'
    )
    codeline = require(cd.find('.//codeline'))
    before = _reconstruct_code(codeline)
    assert fixups.fix_programlisting(cd) is True
    spans = codeline.findall('highlight')
    assert len(spans) == 1
    assert spans[0].get('class') == 'normal'
    assert _reconstruct_code(codeline) == before == 'using x = int;'


def test_collapse_codeline_highlights_preserves_refs():
    cd = E(
        '<compounddef><programlisting filename=".cpp"><codeline>'
        '<highlight class="normal"><ref refid="r1">Foo</ref><sp/>f;</highlight>'
        '<highlight class="comment"><sp/>//<sp/>note</highlight>'
        '</codeline></programlisting></compounddef>'
    )
    codeline = require(cd.find('.//codeline'))
    before = _reconstruct_code(codeline)
    assert fixups.fix_programlisting(cd) is True
    span = require(codeline.find('highlight'))
    ref = require(span.find('ref'))
    assert ref.get('refid') == 'r1' and ref.text == 'Foo'
    assert _reconstruct_code(codeline) == before == 'Foo f; // note'


def test_collapse_codeline_highlights_noop_on_single_normal_span():
    cd = E(
        '<compounddef><programlisting filename=".cpp">'
        '<codeline><highlight class="normal">already clean</highlight></codeline>'
        '</programlisting></compounddef>'
    )
    assert fixups.fix_programlisting(cd) is False


def test_fix_leading_list_item_folds_first_item_into_list():
    # '@see - @ref a' / '- @ref b': doxygen strands the first item as inline '- <ref/>' text directly
    # before the <itemizedlist> holding the rest; the fix folds it into a proper first <listitem>.
    cd = E(
        '<compounddef><detaileddescription><para><simplesect kind="see">'
        '<para>- <ref refid="a" kindref="compound">A</ref>'
        '<itemizedlist><listitem><para><ref refid="b" kindref="compound">B</ref></para></listitem></itemizedlist>'
        '</para></simplesect></para></detaileddescription></compounddef>'
    )
    assert fixups.fix_leading_list_item(cd) is True
    para = require(require(cd.find('.//simplesect')).find('para'))
    assert (para.text or '').strip() == ''  # no stray '- ' text left in the para
    lists = para.findall('itemizedlist')
    assert len(lists) == 1
    items = lists[0].findall('listitem')
    assert len(items) == 2
    refs = [require(li.find('.//ref')) for li in items]
    assert [r.get('refid') for r in refs] == ['a', 'b']
    assert [r.text for r in refs] == ['A', 'B']


def test_fix_leading_list_item_plain_text_first_item():
    cd = E(
        '<compounddef><detaileddescription><para><simplesect kind="see">'
        '<para>- first<itemizedlist><listitem><para>second</para></listitem></itemizedlist></para>'
        '</simplesect></para></detaileddescription></compounddef>'
    )
    assert fixups.fix_leading_list_item(cd) is True
    items = require(cd.find('.//itemizedlist')).findall('listitem')
    assert [require(li.find('para')).text for li in items] == ['first', 'second']


def test_fix_leading_list_item_noop_on_clean_list():
    # body already a proper list (the list started on the next line) - nothing to fold
    cd = E(
        '<compounddef><detaileddescription><para><simplesect kind="see"><para>'
        '<itemizedlist><listitem><para>one</para></listitem><listitem><para>two</para></listitem></itemizedlist>'
        '</para></simplesect></para></detaileddescription></compounddef>'
    )
    assert fixups.fix_leading_list_item(cd) is False


def test_fix_leading_list_item_noop_without_following_list():
    # a single inline item (no <itemizedlist> to merge into) is left as-is
    cd = E('<compounddef><para>- <ref refid="a">A</ref></para></compounddef>')
    assert fixups.fix_leading_list_item(cd) is False


def test_fix_leading_list_item_ignores_intro_text_before_list():
    # a paragraph that legitimately introduces a list (no leading bullet) must not be touched
    cd = E(
        '<compounddef><para>Intro:'
        '<itemizedlist><listitem><para>one</para></listitem></itemizedlist></para></compounddef>'
    )
    assert fixups.fix_leading_list_item(cd) is False


_LIST = '<itemizedlist><listitem><para>one</para></listitem></itemizedlist>'


@pytest.mark.parametrize('kind', ['see', 'note', 'return'])
@pytest.mark.parametrize(
    'before,after',
    [
        ('<simplesect kind="{}"><para/></simplesect> {}', '<simplesect kind="{}"><para>{}</para></simplesect>'),
        ('<simplesect kind="{}"><para/></simplesect>{}text', '<simplesect kind="{}"><para>{}</para></simplesect>text'),
        (
            '<simplesect kind="{}"><para> </para></simplesect></para><para>{}',
            '<simplesect kind="{}"><para>{}</para></simplesect>',
        ),
        (
            '<simplesect kind="{}"><para/></simplesect></para><para>{}text',
            '<simplesect kind="{}"><para>{}</para></simplesect></para><para>text',
        ),
    ],
    ids=['list', 'list and text', 'list in the next paragraph', 'list and text in the next paragraph'],
)
def test_a_list_after_an_empty_block_moves_into_the_block(kind, before, after):
    cd = E(f'<detaileddescription><para>{before.format(kind, _LIST)}</para></detaileddescription>')
    assert fixups.move_lists_into_empty_blocks(cd) is True
    assert etree.tostring(cd, encoding='unicode') == (
        f'<detaileddescription><para>{after.format(kind, _LIST)}</para></detaileddescription>'
    )
    assert fixups.move_lists_into_empty_blocks(cd) is False


@pytest.mark.parametrize(
    'xml',
    [
        f'<simplesect kind="see"><para>a</para></simplesect>{_LIST}',
        f'<simplesect kind="see"><para><ref refid="a">a</ref></para></simplesect>{_LIST}',
        f'<simplesect kind="par"><title>Title</title><para/></simplesect>{_LIST}',
        f'<simplesect kind="see"><para/></simplesect>text{_LIST}',
        f'<simplesect kind="see"><para/></simplesect></para><para>text{_LIST}',
        '<simplesect kind="see"><para/></simplesect></para><para>text',
        '<simplesect kind="see"><para/></simplesect>',
    ],
)
def test_a_list_that_does_not_belong_to_an_empty_block_does_not_move(xml):
    xml = f'<detaileddescription><para>{xml}</para></detaileddescription>'
    cd = E(xml)
    assert fixups.move_lists_into_empty_blocks(cd) is False
    assert etree.tostring(cd) == etree.tostring(E(xml))
