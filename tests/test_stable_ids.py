#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the names that replace the hashes from doxygen (poxy.pipeline.stable_ids).
"""

import re
import types
import typing

import pytest
from lxml import etree

from poxy import paths, xml_utils
from poxy.pipeline import stable_ids
from poxy.pipeline.documents import Document

HASH = 'a0123456789abcdef0123456789abcde'


def _documents(path, *compounds: str) -> dict:
    documents = {}
    for compound in compounds:
        root = xml_utils.read(f'<doxygen>{compound}</doxygen>')
        id = root[0].get('id')
        (path / f'{id}.xml').write_text('')
        documents[id] = Document(path / f'{id}.xml', root)
    return documents


def _member(id: str, name: str, *, kind='function', line=1, file='a.h', args='()', prot='public', body='') -> str:
    location = f'<location file="{file}" line="{line}" column="1"/>'
    return (
        f'<memberdef kind="{kind}" id="{id}" prot="{prot}"><name>{name}</name><argsstring>{args}</argsstring>'
        f'{body}{location}</memberdef>'
    )


def _class(*members: str, id='classc', extra='') -> str:
    return f'<compounddef id="{id}" kind="class"><sectiondef>{"".join(members)}</sectiondef>{extra}</compounddef>'


def _context(input_dir) -> typing.Any:
    return types.SimpleNamespace(verbose_logger=None, input_dir=input_dir)


@pytest.mark.parametrize(
    'name,anchor',
    [
        ('push_back', 'push_back'),
        ('~array', '~array'),
        ('val_1', 'val-1'),
        ('m_10_11', 'm-10-11'),
        ('operator==', 'operator-eq'),
        ('operator ==', 'operator-eq'),
        ('operator()', 'operator-call'),
        ('operator<<', 'operator-shl'),
        ('operator<<=', 'operator-shl-assign'),
        ('operator<=', 'operator-le'),
        ('operator+=', 'operator-plus-assign'),
        ('operator->*', 'operator-arrow-star'),
        ('operator bool', 'operator-bool'),
        ('operator std::vector< T >', 'operator-std-vector-T'),
        ('operator new[]', 'operator-new'),
        ('operator""_km', 'operator-_km'),
        ('operators', 'operators'),
        ('get< int >', 'get-int'),
        ('@0', 'function'),
        ('', 'function'),
        ('gr\xf6\xdfe', 'gr\xf6\xdfe'),
    ],
)
def test_make_anchor(name, anchor):
    assert stable_ids.make_anchor(name, 'function') == anchor
    assert '_1' not in anchor


def test_reserved_anchors_match_the_templates():
    ids = set()
    for template in (paths.MCSS / 'documentation' / 'templates' / 'doxygen').rglob('*.*'):
        ids.update(re.findall(r'\bid="([a-zA-Z_]\w*)"', template.read_text(encoding='utf-8')))
    assert ids == stable_ids.RESERVED_ANCHORS


def test_overloads_are_numbered_in_source_order(tmp_path):
    documents = _documents(
        tmp_path,
        _class(
            _member('classc_1a3', 'f', line=30),
            _member('classc_1a2', 'f', line=9),
            _member('classc_1a1', 'f', line=1, prot='private'),
            _member('classc_1a4', 'g', line=5),
        ),
    )
    assert stable_ids.make_member_ids(documents) == {
        'classc_1a2': 'classc_1f',
        'classc_1a3': 'classc_1f-2',
        'classc_1a1': 'classc_1f-3',
        'classc_1a4': 'classc_1g',
    }


def test_an_anchor_does_not_collide_with_another_id_on_the_page(tmp_path):
    section = '<detaileddescription><sect1 id="classc_1intro_1x"/><anchor id="classc_1here"/></detaileddescription>'
    group = '<sectiondef kind="user-defined"><header>Element access</header></sectiondef>'
    group += '<sectiondef kind="user-defined"><header>Capacity!</header></sectiondef>'
    documents = _documents(
        tmp_path,
        _class(
            _member('classc_1a1', 'search'),
            _member('classc_1a2', 'here'),
            _member('classc_1a3', 'capacity'),
            _member('classc_1a4', 'val-1'),
            _member('classc_1a5', 'val_1', line=2),
            extra=section + group,
        ),
        _class(_member('classd_1a1', 'here', line=3), id='classd'),
    )
    assert stable_ids.make_member_ids(documents) == {
        'classc_1a1': 'classc_1search-2',
        'classc_1a2': 'classc_1here-2',
        'classc_1a3': 'classc_1capacity-2',
        'classc_1a4': 'classc_1val-1',
        'classc_1a5': 'classc_1val-1-2',
        'classd_1a1': 'classd_1here',
    }


def test_enum_values(tmp_path):
    values = '<enumvalue id="classc_1a1a1"><name>red</name></enumvalue>'
    values += '<enumvalue id="classc_1a1a2"><name>blue</name></enumvalue>'
    documents = _documents(
        tmp_path,
        _class(
            _member('classc_1a1', 'colour', kind='enum', body=values),
            _member('classc_1a2', '@1', kind='enum', body='<enumvalue id="classc_1a2a1"><name>red</name></enumvalue>'),
        ),
    )
    assert stable_ids.make_member_ids(documents) == {
        'classc_1a1': 'classc_1colour',
        'classc_1a1a1': 'classc_1colour-red',
        'classc_1a1a2': 'classc_1colour-blue',
        'classc_1a2': 'classc_1enum',
        'classc_1a2a1': 'classc_1enum-red',
    }


def test_replace_ids(tmp_path):
    old = f'classc_1{HASH}'
    reference = f'<ref refid="{old}" kindref="member"/><ref refid="{old}" external="x.xml"/>'
    documents = _documents(
        tmp_path,
        _class(_member(old, 'f')),
        f'<compounddef id="page" kind="page"><para>{reference}</para></compounddef>',
    )
    ids = stable_ids.make_member_ids(documents)
    stable_ids.replace_ids(_context(tmp_path), documents, ids)
    assert documents['classc'].root.find('.//memberdef').get('id') == 'classc_1f'
    assert [ref.get('refid') for ref in documents['page'].root.iter('ref')] == ['classc_1f', old]
    assert stable_ids.old_anchors_by_page(ids) == {'classc.html': {'f': HASH}}


@pytest.mark.parametrize('checkout', ['one', 'two'])
def test_the_page_of_a_directory_does_not_depend_on_the_checkout(tmp_path, checkout):
    input_dir = tmp_path / checkout / 'docs'

    def directory(id, path):
        return f'<compounddef id="{id}" kind="dir"><location file="{path}/"/></compounddef>'

    documents = _documents(
        tmp_path,
        directory('dir_1', input_dir.as_posix()),
        directory('dir_2', (tmp_path / checkout / 'include' / 'Lib++').as_posix()),
        directory('dir_3', 'include/lib'),
        '<compounddef id="page" kind="page"><para><ref refid="dir_2"/></para></compounddef>',
    )
    ids = stable_ids.make_directory_ids(_context(input_dir), documents)
    assert ids == {'dir_1': 'dir_root', 'dir_2': 'dir_include_lib', 'dir_3': 'dir_include_lib-2'}

    stable_ids.replace_ids(_context(input_dir), documents, ids)
    assert sorted(documents) == ['dir_include_lib', 'dir_include_lib-2', 'dir_root', 'page']
    assert all(document.id == id for id, document in documents.items())
    assert documents['page'].root.find('.//ref').get('refid') == 'dir_include_lib'
    assert not (tmp_path / 'dir_1.xml').exists()


def test_replace_tagfile_anchors():
    root = etree.fromstring(
        '<tagfile><compound kind="class"><filename>classc.html</filename>'
        '<member kind="enumeration"><name>e</name><anchorfile>classc.html</anchorfile><anchor>a1</anchor>'
        '<enumvalue file="classc.html" anchor="a1a1">x</enumvalue></member>'
        '<member kind="function"><name>f</name><anchorfile>other.html</anchorfile><anchor>a1</anchor></member>'
        '</compound></tagfile>'
    )
    stable_ids.replace_tagfile_anchors(root, {'classc_1a1': 'classc_1e', 'classc_1a1a1': 'classc_1e-x'})
    assert [anchor.text for anchor in root.iter('anchor')] == ['e', 'a1']
    assert [value.get('anchor') for value in root.iter('enumvalue')] == ['e-x']
