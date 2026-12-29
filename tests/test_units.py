#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Fast, deterministic unit tests for poxy's helpers. These do not use the network, and only a few of them run
doxygen, so they run in the full python matrix as the project's primary safety net.
"""

import datetime
import http.server
import os
import re
import shutil
import subprocess
import sys
import threading
import typing
from pathlib import Path

import bs4
import pytest
import requests
from bs4.element import Tag
from lxml import etree
from utils import POXY_MAIN, doxygen_available, make_context

from poxy import blog, config, css, doxygen, project, repos, schemas, soup, svg, utils
from poxy.main import (
    blog_post_front_matter,
    blog_post_path,
    blog_post_stem,
    main,
    resolve_blog_dir,
    resolve_config_path,
    split_config_and_title,
    split_tag_list,
    toml_string,
)
from poxy.pipeline.doxyfile import preprocess_doxyfile
from poxy.pipeline.xml import compile_regexes
from poxy.project import Context
from poxy.version import VERSION, VERSION_STRING

# ----------------------------------------------------------------------------------------------------------------------
# utils
# ----------------------------------------------------------------------------------------------------------------------


def test_regex_or_matches_any_alternative():
    rx = utils.regex_or(('foo', 'bar'))
    assert rx.search('xxfooxx')
    assert rx.search('--bar--')
    assert not rx.search('baz')


def test_regex_or_with_no_inputs_has_an_empty_pattern():
    rx = utils.regex_or([])
    assert rx.pattern == ''


def test_regex_or_applies_prefix_suffix_and_flags():
    rx = utils.regex_or(('foo',), pattern_prefix='^', pattern_suffix='$', flags=re.IGNORECASE)
    assert rx.fullmatch('FOO')
    assert not rx.search('a foo b')


def test_regex_trie_matches_inputs():
    rx = re.compile(utils.regex_trie('apple', 'apply', 'apt'))
    for word in ('apple', 'apply', 'apt'):
        assert rx.fullmatch(word), word
    assert not rx.fullmatch('ap')


def test_combine_dicts_is_nondestructive_and_right_biased():
    x = {'a': 1, 'b': 2}
    y = {'b': 3, 'c': 4}
    z = utils.combine_dicts(x, y)
    assert z == {'a': 1, 'b': 3, 'c': 4}
    assert x == {'a': 1, 'b': 2}  # original untouched


@pytest.mark.parametrize(
    'value,expected',
    [
        ('https://example.com/x', True),
        ('http://a.b', True),
        ('file:///tmp/x', True),
        ('ftp://host/path', True),
        ('/home/user/file', False),
        ('C:/Windows/x', False),
        ('relative/path', False),
        ('', False),
    ],
)
def test_is_uri(value, expected):
    assert utils.is_uri(value) is expected


@pytest.mark.parametrize(
    'value,expected',
    [
        ('github://owner/repo/file.tagfile.xml', True),
        ('github://owner/repo/sub/dir/file.xml', True),
        ('github://owner/repo/file.xml@gh-pages', True),
        ('https://example.com/x.tagfile.xml', False),  # plain https is not a github:// source
        ('github://owner/repo', False),  # missing path
        ('github://owner', False),
        ('', False),
    ],
)
def test_is_github_uri(value, expected):
    assert utils.is_github_uri(value) is expected


@pytest.mark.parametrize(
    'value,owner,repo,path,ref',
    [
        ('github://o/r/a.xml', 'o', 'r', 'a.xml', None),
        ('github://o/r/sub/a.xml', 'o', 'r', 'sub/a.xml', None),
        ('github://o/r/a.xml@gh-pages', 'o', 'r', 'a.xml', 'gh-pages'),
        ('github://o/r/sub/a.xml@main', 'o', 'r', 'sub/a.xml', 'main'),
        ('github://o/r/a.xml@release', 'o', 'r', 'a.xml', 'release'),
        ('github://o/r/a.xml@release:v1.2.3', 'o', 'r', 'a.xml', 'release:v1.2.3'),
    ],
)
def test_github_tagfile_uri_groups(value, owner, repo, path, ref):
    m = utils.GITHUB_TAGFILE_URI.fullmatch(value)
    assert m is not None
    assert (m.group('owner'), m.group('repo'), m.group('path'), m.group('ref')) == (owner, repo, path, ref)


def test_github_token_prefers_env(monkeypatch):
    monkeypatch.setenv('GH_TOKEN', 'tok-from-gh-token')
    monkeypatch.delenv('GITHUB_TOKEN', raising=False)
    assert utils.github_token() == 'tok-from-gh-token'


def test_github_token_falls_back_to_github_token_env(monkeypatch):
    monkeypatch.delenv('GH_TOKEN', raising=False)
    monkeypatch.setenv('GITHUB_TOKEN', 'tok-from-github-token')
    assert utils.github_token() == 'tok-from-github-token'


def test_path_exists_false_on_overlong_component(tmp_path):
    # a path component longer than the filesystem limit (255 bytes) makes stat() raise ENAMETOOLONG;
    # path_exists must treat that as absent rather than propagating the OSError (marzer/poxy#21)
    overlong = tmp_path / (('a' * 300) + '.xml')
    assert utils.path_exists(overlong) is False


def test_path_exists_true_for_real_file(tmp_path):
    f = tmp_path / 'real.xml'
    f.write_text('x')
    assert utils.path_exists(f) is True


@pytest.mark.skipif(not doxygen_available(), reason='doxygen not found on PATH')
def test_ai_instruction_files_are_excluded_by_name(tmp_path):
    ctx = make_context(tmp_path)
    preprocess_doxyfile(ctx)
    doxyfile = ctx.doxyfile_path.read_text(encoding='utf-8')
    for name in ('AGENTS.md', 'CLAUDE.md', 'BUGBOT.md'):
        assert f'*/{name}' in doxyfile


@pytest.mark.parametrize(
    'text,split,expected',
    [
        ('a::b::c', '::', 'c'),
        ('std::vector', '::', 'vector'),
        ('noseparator', '::', 'noseparator'),
        ('trailing::', '::', ''),
    ],
)
def test_tail(text, split, expected):
    assert utils.tail(text, split) == expected


def test_remove_duplicates_preserves_first_seen_order():
    assert utils.remove_duplicates([3, 1, 3, 2, 1, 3]) == [3, 1, 2]


def test_temp_dir_name_sanitizes_punctuation():
    out = utils.temp_dir_name_for('My Project: v1.0/foo')
    assert re.fullmatch(r'[A-Za-z0-9._]+', out), out
    assert ' ' not in out and ':' not in out and '/' not in out


@pytest.mark.parametrize('char,count', [('x', 256), ('x', 500), ('é', 200), ('\U0001f389', 100)])
def test_temp_dir_name_fits_in_a_path_component(char, count):
    assert len(utils.temp_dir_name_for(char * count).encode('utf-8')) <= 255


def test_temp_dir_name_differs_for_paths_that_sanitize_alike():
    names = {utils.temp_dir_name_for(p) for p in ('/home/a/b_c', '/home/a_b/c', '/home/a/b/c')}
    assert len(names) == 3


def test_temp_dir_name_is_the_same_for_a_path_and_its_text():
    path = Path('/home/a/b')
    assert utils.temp_dir_name_for(path) == utils.temp_dir_name_for(str(path))


class _NotFoundHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_error(404)

    def log_message(self, format, *args):
        pass


@pytest.mark.parametrize('download', [utils.download_text, utils.download_binary])
def test_download_raises_on_an_http_error(download):
    with http.server.HTTPServer(('127.0.0.1', 0), _NotFoundHandler) as server:
        threading.Thread(target=server.handle_request, daemon=True).start()
        with pytest.raises(requests.HTTPError):
            download(f'http://127.0.0.1:{server.server_port}/x')


@pytest.mark.parametrize('text', ['"abc"', "'abc'", 'abc'])
def test_css_strip_quotes(text):
    assert css.strip_quotes(text) == 'abc'


def test_css_strip_comments():
    assert css.strip_comments('a{}/**/b{}/* c\n */d{}') == 'a{}b{}d{}'


@pytest.mark.parametrize('name,expected', [('../mcss/css/grid.css', True), ('m-grid.css', False)])
def test_css_resolve_imports_detects_the_files_of_mcss(tmp_path, monkeypatch, name, expected):
    monkeypatch.setattr(css.paths, 'MCSS', tmp_path / 'mcss')
    (tmp_path / 'css').mkdir()
    (tmp_path / 'mcss/css').mkdir(parents=True)
    (tmp_path / 'css' / name).write_text('a{}', encoding='utf-8')
    text, had_mcss_files = css.resolve_imports(f'@import url("{name}");', cwd=tmp_path / 'css')
    assert 'a{}' in text
    assert had_mcss_files == expected


@pytest.mark.parametrize(
    'text,expected',
    [('#ff0000', (0.628, 0.258, 29.2)), ('#F00', (0.628, 0.258, 29.2)), ('#5b9dd9', (0.677, 0.112, 247.6))],
)
def test_hex_to_oklch(text, expected):
    assert css.hex_to_oklch(text) == pytest.approx(expected, abs=0.05)


def test_hex_to_oklch_of_a_grey_has_no_chroma():
    lightness, chroma, _ = css.hex_to_oklch('#808080')
    assert lightness == pytest.approx(0.6, abs=0.01)
    assert chroma == pytest.approx(0, abs=1e-4)


@pytest.mark.parametrize(
    'text,expected',
    [
        ('a\n{\n\tcolor: red;\n\tmargin: 0 1px;\n}\n\nb { top: 0; }', 'a{color: red;margin: 0 1px}\nb{top: 0}'),
        ('@media (x) {\n\ta, b > c { top: 0; }\n}', '@media (x){a,b>c{top: 0}}'),
        ('a { width: calc(1px + 2px); }', 'a{width: calc(1px + 2px)}'),
        ('a :hover { top: 0; }', 'a :hover{top: 0}'),
        ('a { content: " ;  } "; }', 'a{content: " ;  } "}'),
        ("a { background: url('x;  y'); }", "a{background: url('x;  y')}"),
        ("/* it's  { kept; } */\na { top: 0; }", "/* it's  { kept; } */\na{top: 0}"),
    ],
)
def test_css_minify(text, expected):
    assert css.minify(text) == expected


def test_the_shipped_stylesheet_is_up_to_date(tmp_path, monkeypatch):
    shipped = (css.paths.GENERATED / 'poxy.css').read_text(encoding='utf-8')
    written = {}
    monkeypatch.setattr(css, 'write_text', lambda path, text, **_: written.update({path.name: text}))
    css.regenerate_builtin_styles()
    assert written['poxy.css'] == shipped, 'run poxy --update-styles'


def test_release_badge_uri_is_a_string():
    assert isinstance(repos.GitHub('a/b').release_badge_uri, str)


@pytest.mark.parametrize(
    'type,text,uri',
    [
        (repos.GitHub, ' user / repo.name ', 'https://github.com/user/repo.name'),
        (repos.GitLab, 'user:repo', 'https://gitlab.com/user/repo'),
        (repos.GitLab, 'group/subgroup/project', 'https://gitlab.com/group/subgroup/project'),
    ],
)
def test_repository_uri(type, text, uri):
    assert type(text).uri == uri


@pytest.mark.parametrize(
    'type,text',
    [(repos.GitHub, 'user'), (repos.GitHub, 'a/b/c'), (repos.GitLab, 'project'), (repos.GitLab, 'group//project')],
)
def test_an_invalid_repository_is_an_error(type, text):
    with pytest.raises(utils.Error, match='could not extract'):
        type(text)


def test_repos_exports_every_repository_type():
    assert {t.__name__ for t in repos.TYPES} <= set(repos.__all__)


def test_autolink_alternatives_all_respect_word_boundaries():
    context = Context.__new__(Context)
    context.autolinks = (('foo|bar', 'uri'),)
    context.code_blocks = config.CodeBlocks({}, {})
    compile_regexes(context)
    pattern = typing.cast(re.Pattern, context.autolinks[0][0])
    assert pattern.search('a foo b') and pattern.search('a bar b')
    assert not pattern.search('food') and not pattern.search('crowbar')


# ----------------------------------------------------------------------------------------------------------------------
# svg
# ----------------------------------------------------------------------------------------------------------------------


def _svg(tmp_path, content: str, **kwargs) -> str:
    path = tmp_path / 'x.svg'
    path.write_text(content)
    return str(svg.SVG(path, **kwargs))


def test_svg_prefixes_ids_and_the_references_to_them(tmp_path):
    out = _svg(
        tmp_path,
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
        '<style>.x { fill: url(#a) }</style>'
        '''<g id='a' data-grid="z"/><use href="#a"/><use xlink:href="#a"/><path fill="url(#a)"/><a href="b.html#c"/>'''
        '</svg>',
        root_id='r',
    )
    root = etree.fromstring(out)
    assert root.get('id') == 'r'
    assert '<g id="r-a" data-grid="z"/>' in out
    assert '<use href="#r-a"/><use xlink:href="#r-a"/><path fill="url(#r-a)"/><a href="b.html#c"/>' in out
    assert 'fill: url(#r-a)' in out


def test_svg_prefixes_id_selectors_but_not_colours(tmp_path):
    out = _svg(tmp_path, '<svg><style>#abc, #x { fill: #abc }</style><g id="abc"/></svg>', id_namespace='r')
    assert '<style>#r-abc, #x { fill: #abc }</style><g id="r-abc"/>' in out


@pytest.mark.parametrize('xmlns', ['', ' xmlns="http://www.w3.org/2000/svg"'])
def test_svg_declares_its_namespace_once(tmp_path, xmlns):
    out = _svg(tmp_path, f'<svg{xmlns}><g/></svg>')
    assert out.count('xmlns="http://www.w3.org/2000/svg"') == 1


def test_regex_replacer_collects_groups_and_reports_match():
    rx = re.compile(r'<(\w+)>')
    rep = utils.RegexReplacer(rx, lambda m, data: (data.append(m[1]), '[' + m[1] + ']')[1], 'a <b> c <d>')
    assert bool(rep) is True
    assert str(rep) == 'a [b] c [d]'
    assert len(rep) == 2
    assert rep[0] == 'b' and rep[1] == 'd'


def test_regex_replacer_reports_no_match():
    rx = re.compile(r'<(\w+)>')
    rep = utils.RegexReplacer(rx, lambda m, data: m[0], 'nothing here')
    assert bool(rep) is False
    assert str(rep) == 'nothing here'


def test_error_joins_message_parts():
    assert str(utils.Error('a', 'b', 'c')) == 'a b c'


# ----------------------------------------------------------------------------------------------------------------------
# soup (bs4 helpers)
# ----------------------------------------------------------------------------------------------------------------------


def _soup(html: str) -> bs4.BeautifulSoup:
    return bs4.BeautifulSoup(html, 'html.parser')


def test_class_helpers_roundtrip():
    tag = _soup('<div></div>').div
    assert isinstance(tag, Tag)
    assert soup.get_classes(tag) == []
    assert soup.add_class(tag, 'a') is True
    assert soup.add_class(tag, 'a') is False  # already present
    soup.add_class(tag, ('b', 'c'))
    assert soup.get_classes(tag) == ['a', 'b', 'c']
    assert soup.has_any_classes(tag, 'x', 'b') is True
    assert soup.has_any_classes(tag, 'x', 'y') is False
    assert soup.remove_class(tag, 'b') is True
    assert soup.get_classes(tag) == ['a', 'c']
    soup.set_class(tag, 'only')
    assert soup.get_classes(tag) == ['only']


def test_remove_last_class_drops_attribute():
    tag = _soup('<div class="a"></div>').div
    assert isinstance(tag, Tag)
    soup.remove_class(tag, 'a')
    assert 'class' not in tag.attrs


# ----------------------------------------------------------------------------------------------------------------------
# schemas
# ----------------------------------------------------------------------------------------------------------------------


def test_value_or_array_coerces_scalar_to_list():
    s = schemas.Schema(schemas.ValueOrArray(str))
    assert s.validate('x') == ['x']
    assert s.validate(['x', 'y']) == ['x', 'y']


def test_value_or_array_enforces_fixed_length():
    s = schemas.Schema(schemas.ValueOrArray(int, length=2))
    assert s.validate([1, 2]) == [1, 2]
    with pytest.raises(schemas.SchemaError):
        s.validate([1, 2, 3])


def test_stripped_trims_and_can_reject_empty():
    assert schemas.Schema(schemas.Stripped(str)).validate('  hi  ') == 'hi'
    with pytest.raises(schemas.SchemaError, match='^x cannot be blank$'):
        schemas.Schema(schemas.Stripped(str, allow_empty=False, name='x')).validate('   ')


@pytest.mark.parametrize('allow_empty', [True, False])
def test_stripped_reports_a_wrong_type_as_such(allow_empty):
    with pytest.raises(schemas.SchemaError, match='^x: expected string$'):
        schemas.Schema(schemas.Stripped(str, allow_empty=allow_empty, name='x')).validate(5)


# ----------------------------------------------------------------------------------------------------------------------
# version
# ----------------------------------------------------------------------------------------------------------------------


def test_version_is_three_part_tuple_matching_string():
    assert isinstance(VERSION, tuple)
    assert len(VERSION) == 3
    assert all(isinstance(v, int) for v in VERSION)
    assert VERSION_STRING == '.'.join(str(v) for v in VERSION)


def test_version_file_on_disk_is_a_clean_triplet():
    # the wheel build (setuptools file=) and the release tag (v$version) read this file raw, so it must be
    # exactly a 3-part numeric semver - no comment header, no extra lines, no pre-release suffix.
    raw = (Path(__file__).parents[1] / r'VERSION').read_text(encoding='utf-8')
    stripped = raw.strip()
    assert '\n' not in stripped
    parts = stripped.split('.')
    assert len(parts) == 3
    assert all(p.isdigit() for p in parts)
    assert stripped == VERSION_STRING


@pytest.mark.parametrize(
    'packages,dist_info_beside,pyproject,expected',
    [
        ('deps', False, True, '9.8.7'),
        ('src', True, True, '9.8.7'),
        ('src', False, False, '9.8.7'),
        ('src', False, True, '3.2.0'),
    ],
    ids=['copy_outside_src', 'target_install_into_src', 'src_without_pyproject', 'source_tree'],
)
def test_the_version_file_is_read_only_from_a_source_tree(tmp_path, packages, dist_info_beside, pyproject, expected):
    host = tmp_path / 'host'
    package = host / packages / 'poxy'
    package.mkdir(parents=True)
    (package / '__init__.py').write_text('', encoding='utf-8')
    for name in ('paths.py', 'version.py'):
        shutil.copyfile(Path(__file__).resolve().parents[1] / 'src' / 'poxy' / name, package / name)
    if pyproject:
        (host / 'pyproject.toml').write_text('', encoding='utf-8')
    (host / 'VERSION').write_text('3.2.0\n', encoding='utf-8')
    site = host / packages if dist_info_beside else tmp_path / 'site'
    metadata = site / 'poxy-9.8.7.dist-info' / 'METADATA'
    metadata.parent.mkdir(parents=True)
    metadata.write_text('Metadata-Version: 2.1\nName: poxy\nVersion: 9.8.7\n', encoding='utf-8')
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(host / packages), str(tmp_path / 'site')])}
    result = subprocess.run(
        [sys.executable, '-c', 'from poxy.version import VERSION_STRING; print(VERSION_STRING)'],
        capture_output=True,
        encoding='utf-8',
        check=False,
        env=env,
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


# ----------------------------------------------------------------------------------------------------------------------
# config.Inputs (regression: the 'ignore' key used to be silently dropped, so it filtered nothing)
# ----------------------------------------------------------------------------------------------------------------------


def test_inputs_ignore_excludes_matching_paths(tmp_path):
    (tmp_path / 'keep.hpp').write_text('', encoding='utf-8')
    (tmp_path / 'dropme_xyz.hpp').write_text('', encoding='utf-8')
    inputs = config.Inputs(
        {'src': {'paths': ['keep.hpp', 'dropme_xyz.hpp'], 'ignore': ['dropme_xyz']}}, 'src', tmp_path
    )
    names = {p.name for p in inputs.paths}
    assert 'keep.hpp' in names
    assert 'dropme_xyz.hpp' not in names


def test_inputs_without_ignore_keeps_all_paths(tmp_path):
    (tmp_path / 'keep.hpp').write_text('', encoding='utf-8')
    (tmp_path / 'dropme_xyz.hpp').write_text('', encoding='utf-8')
    inputs = config.Inputs({'src': {'paths': ['keep.hpp', 'dropme_xyz.hpp']}}, 'src', tmp_path)
    names = {p.name for p in inputs.paths}
    assert names == {'keep.hpp', 'dropme_xyz.hpp'}


# ----------------------------------------------------------------------------------------------------------------------
# doxygen version policy + capabilities
# ----------------------------------------------------------------------------------------------------------------------


class _WarningSink:
    def __init__(self):
        self.warnings = []

    def warning(self, msg, indent=None):
        self.warnings.append(msg)


def test_check_supported_rejects_too_old(monkeypatch):
    monkeypatch.setattr(doxygen, 'version', lambda: (1, 8, 0))
    monkeypatch.setattr(doxygen, 'raw_version_string', lambda: '1.8.0')
    with pytest.raises(utils.Error):
        doxygen.check_supported(_WarningSink())


def test_check_supported_warns_on_untested_new(monkeypatch):
    newer = (
        doxygen.HIGHEST_TESTED_VERSION[0],
        doxygen.HIGHEST_TESTED_VERSION[1],
        doxygen.HIGHEST_TESTED_VERSION[2] + 1,
    )
    monkeypatch.setattr(doxygen, 'version', lambda: newer)
    sink = _WarningSink()
    doxygen.check_supported(sink)
    assert len(sink.warnings) == 1


def test_check_supported_warns_on_an_unsupported_release(monkeypatch):
    monkeypatch.setattr(doxygen, 'version', lambda: (1, 9, 7))
    sink = _WarningSink()
    doxygen.check_supported(sink)
    assert len(sink.warnings) == 1
    assert 'not supported' in sink.warnings[0]


def test_check_supported_silent_within_range(monkeypatch):
    monkeypatch.setattr(doxygen, 'version', lambda: doxygen.REFERENCE_VERSION)
    sink = _WarningSink()
    doxygen.check_supported(sink)
    assert sink.warnings == []


@pytest.mark.parametrize(
    'version,expected', [((1, 16, 1), False), ((1, 17, 0), True), ((1, 17, 1), True), ((1, 18, 0), False)]
)
def test_duplicates_markdown_anchor_link_text(monkeypatch, version, expected):
    monkeypatch.setattr(doxygen, 'version', lambda: version)
    assert doxygen.duplicates_markdown_anchor_link_text() is expected


def test_has_unresolved_member_references_boundary(monkeypatch):
    monkeypatch.setattr(doxygen, 'version', lambda: (1, 9, 6))
    assert doxygen.has_unresolved_member_references() is False
    monkeypatch.setattr(doxygen, 'version', lambda: (1, 9, 7))
    assert doxygen.has_unresolved_member_references() is True


# ----------------------------------------------------------------------------------------------------------------------
# tagfile normalisation (version-independence)
# ----------------------------------------------------------------------------------------------------------------------


def test_collect_namespace_member_keys_maps_ids_to_anchors(tmp_path):
    from poxy.pipeline.documents import load_documents
    from poxy.pipeline.xml import collect_namespace_member_keys

    (tmp_path / 'namespacetest.xml').write_text(
        '<doxygen>'
        '<compounddef kind="namespace"><compoundname>test</compoundname>'
        '<sectiondef><memberdef kind="enum" id="code_8h_1aDEAD"><name>e</name></memberdef></sectiondef>'
        '</compounddef>'
        '<compounddef kind="file"><compoundname>code.h</compoundname>'
        '<sectiondef><memberdef kind="define" id="code_8h_1aBEEF"><name>M</name></memberdef></sectiondef>'
        '</compounddef>'
        '</doxygen>',
        encoding='utf-8',
    )
    # index.xml is skipped, and only namespace members count (the file-scoped #define must not appear)
    (tmp_path / 'index.xml').write_text('<doxygenindex></doxygenindex>', encoding='utf-8')

    assert collect_namespace_member_keys(load_documents(tmp_path)) == {('code_8h.html', 'aDEAD')}


def test_normalize_tagfile_strips_leaked_namespace_members_from_file_compound():
    from poxy import xml_utils
    from poxy.pipeline.xml import normalize_tagfile

    # mimics older doxygen duplicating a namespace enum into the owning file compound while emitting no
    # namespace compound of its own (e.g. an undocumented namespace); the genuine #define must survive
    root = xml_utils.read(
        '<tagfile>'
        '<compound kind="file"><name>code.h</name><filename>code_8h.html</filename>'
        '<member kind="define"><name>M</name><anchorfile>code_8h.html</anchorfile><anchor>aBEEF</anchor></member>'
        '<member kind="enumeration"><name>e</name><anchorfile>code_8h.html</anchorfile><anchor>aDEAD</anchor></member>'
        '</compound>'
        '</tagfile>'
    )

    changed = normalize_tagfile(root, {('code_8h.html', 'aDEAD')})

    assert changed is True
    file_compound = root.find('compound')
    assert file_compound is not None
    members = file_compound.findall('member')
    assert [m.get('kind') for m in members] == ['define']
    assert members[0].findtext('anchor') == 'aBEEF'


# ----------------------------------------------------------------------------------------------------------------------
# define ref resolution (macros referenced from pages, issue #42)
# ----------------------------------------------------------------------------------------------------------------------


def _define_xml(body: str):
    from poxy import xml_utils

    return xml_utils.read(
        f'<doxygen><compounddef kind="page"><detaileddescription>{body}</detaileddescription></compounddef></doxygen>'
    )


def test_collect_defines_maps_names_to_memberdef_ids():
    from poxy import xml_utils
    from poxy.pipeline.xml import collect_defines

    root = xml_utils.read(
        '<doxygen><compounddef kind="file">'
        '<sectiondef>'
        '<memberdef kind="define" id="code_8h_1aBEEF"><name>M</name></memberdef>'
        '<memberdef kind="define" id="group__g_1aF00D"><name>GROUPED</name></memberdef>'
        '<memberdef kind="enum" id="code_8h_1aDEAD"><name>e</name></memberdef>'
        '<memberdef kind="define" id="badid"><name>NO_ANCHOR</name></memberdef>'
        '</sectiondef>'
        '</compounddef></doxygen>'
    )
    assert collect_defines(root) == {'M': 'code_8h_1aBEEF', 'GROUPED': 'group__g_1aF00D'}


def test_collect_defines_picks_smallest_refid_for_duplicate_names():
    from poxy import xml_utils
    from poxy.pipeline.xml import collect_defines

    a = xml_utils.read('<doxygen><memberdef kind="define" id="b_8h_1a2"><name>M</name></memberdef></doxygen>')
    b = xml_utils.read('<doxygen><memberdef kind="define" id="a_8h_1a1"><name>M</name></memberdef></doxygen>')
    defines = collect_defines(a)
    assert collect_defines(b, defines) == {'M': 'a_8h_1a1'}
    # merge order must not matter
    defines = collect_defines(b)
    assert collect_defines(a, defines) == {'M': 'a_8h_1a1'}


def test_resolve_define_refs_replaces_explicit_link_text():
    from poxy import xml_utils
    from poxy.pipeline.xml import resolve_define_refs_in_tree

    root = _define_xml('<para>Use #M and #M_XL, but not #OTHER or x#M or ##M or #M_XLS.</para>')
    changed = resolve_define_refs_in_tree(root, {'M': 'a_8h_1a1', 'M_XL': 'a_8h_1a2'})

    assert changed is True
    para = etree.tostring(xml_utils.require(root.find('.//para')), encoding='unicode')
    assert para == (
        '<para>Use <ref refid="a_8h_1a1" kindref="member">M</ref>'
        ' and <ref refid="a_8h_1a2" kindref="member">M_XL</ref>,'
        ' but not #OTHER or x#M or ##M or #M_XLS.</para>'
    )


def test_resolve_define_refs_handles_leading_trailing_and_nested_positions():
    from poxy.pipeline.xml import resolve_define_refs_in_tree

    root = _define_xml(
        '<para>#M</para><para><itemizedlist><listitem><para>in a bullet: #M</para></listitem></itemizedlist></para>'
    )
    assert resolve_define_refs_in_tree(root, {'M': 'a_8h_1a1'}) is True
    paras = [etree.tostring(p, encoding='unicode') for p in root.iter('para')]
    assert paras[0] == '<para><ref refid="a_8h_1a1" kindref="member">M</ref></para>'
    assert paras[-1] == '<para>in a bullet: <ref refid="a_8h_1a1" kindref="member">M</ref></para>'


def test_resolve_define_refs_skips_code_and_link_contexts_but_not_their_tails():
    from poxy.pipeline.xml import resolve_define_refs_in_tree

    root = _define_xml(
        '<para><computeroutput>#M</computeroutput> tail #M</para>'
        '<para><programlisting><codeline><highlight>#M</highlight></codeline></programlisting></para>'
        '<para><ulink url="https://example.com">#M</ulink></para>'
        '<para><ref refid="a_8h_1a1" kindref="member">#M</ref></para>'
    )
    assert resolve_define_refs_in_tree(root, {'M': 'a_8h_1a1'}) is True
    text = etree.tostring(root, encoding='unicode')
    assert text.count('<ref') == 2  # the pre-existing ref plus the one injected in the tail
    assert '<computeroutput>#M</computeroutput> tail <ref refid="a_8h_1a1" kindref="member">M</ref>' in text
    assert '<highlight>#M</highlight>' in text
    assert '<ulink url="https://example.com">#M</ulink>' in text
    assert '<ref refid="a_8h_1a1" kindref="member">#M</ref>' in text


def test_resolve_define_refs_no_defines_is_a_noop():
    from poxy import xml_utils
    from poxy.pipeline.xml import resolve_define_refs_in_tree

    root = _define_xml('<para>#M</para>')
    assert resolve_define_refs_in_tree(root, {}) is False
    assert etree.tostring(xml_utils.require(root.find('.//para')), encoding='unicode') == '<para>#M</para>'


def test_unlink_code_refs_unwraps_refs_but_leaves_other_content():
    from poxy.pipeline.xml import unlink_code_refs

    root = _define_xml(
        '<para><computeroutput>#<ref refid="a_8h_1a1" kindref="member">M</ref> tail</computeroutput></para>'
        '<para><computeroutput><ref refid="x" kindref="member">a</ref><ref refid="y" kindref="member">b</ref></computeroutput></para>'
        '<para><computeroutput>plain</computeroutput> and a prose <ref refid="z" kindref="member">link</ref></para>'
        '<para><programlisting filename=".cpp"><codeline><highlight class="normal">'
        '<ref refid="structwidget" kindref="compound">widget</ref> w;</highlight></codeline></programlisting></para>'
    )
    assert unlink_code_refs(root) is True
    text = etree.tostring(root, encoding='unicode')
    assert '<computeroutput>#M tail</computeroutput>' in text
    assert '<computeroutput>ab</computeroutput>' in text
    assert '<highlight class="normal">widget w;</highlight>' in text
    assert '<ref refid="z" kindref="member">link</ref>' in text  # refs outside code survive


def test_strip_duplicated_ref_text_only_eats_an_exact_repeat():
    from poxy.pipeline.fixups import strip_duplicated_ref_text

    root = _define_xml(
        '<para>a <ref refid="p_1x" kindref="member">the label</ref>the label and on.</para>'
        '<para>b <ref refid="p_1y" kindref="member">label</ref> label</para>'
        '<para>c <ref refid="p_1z" kindref="member">solo</ref></para>'
    )
    assert strip_duplicated_ref_text(root) is True
    text = etree.tostring(root, encoding='unicode')
    assert '>the label</ref> and on.' in text
    assert '>label</ref> label' in text  # a space between means it is prose, not the doubled label


def test_strip_table_cell_padding_trims_only_the_cell_paragraphs():
    from poxy.pipeline.fixups import strip_table_cell_padding

    root = _define_xml(
        '<para><table rows="1" cols="2"><row>'
        '<entry thead="yes"><para>  option  </para></entry>'
        '<entry thead="no"><para><computeroutput>v</computeroutput>  </para></entry>'
        '</row></table></para><para>prose stays. </para>'
    )
    assert strip_table_cell_padding(root) is True
    text = etree.tostring(root, encoding='unicode')
    assert '<para>option</para>' in text
    assert '<para><computeroutput>v</computeroutput></para>' in text
    assert '<para>prose stays. </para>' in text


def test_split_paragraphs_around_tables_gives_each_table_its_own_para():
    from poxy.pipeline.fixups import split_paragraphs_around_tables

    table = '<table rows="1" cols="1"><row><entry><para>a</para></entry></row></table>'
    root = _define_xml(f'<para>before <computeroutput>c</computeroutput>{table}after</para>')
    assert split_paragraphs_around_tables(root) is True
    text = etree.tostring(root, encoding='unicode')
    assert f'<para>before <computeroutput>c</computeroutput></para><para>{table}</para><para>after</para>' in text
    # already split: the table is alone in its para, so there is nothing to do
    assert split_paragraphs_around_tables(root) is True
    assert etree.tostring(root, encoding='unicode') == text


def test_strip_toc_section_docs_leaves_name_and_reference():
    from poxy.pipeline.fixups import strip_toc_section_docs

    root = _define_xml('')
    compounddef = root.find('compounddef')
    assert compounddef is not None
    compounddef.append(
        etree.fromstring(
            '<tableofcontents><tocsect><name>Overview</name><docs><para>Overview</para></docs>'
            '<reference>p_1overview</reference></tocsect></tableofcontents>'
        )
    )
    assert strip_toc_section_docs(compounddef) is True
    text = etree.tostring(root, encoding='unicode')
    assert '<docs>' not in text
    assert '<name>Overview</name><reference>p_1overview</reference>' in text


def test_strip_markdown_file_anchors_removes_anchor_and_emptied_para():
    from poxy.pipeline.xml import strip_markdown_file_anchors

    root = _define_xml(
        '<para><anchor id="macro_refs_1md_src_2macro__refs"/></para>'
        '<para><anchor id="apage_1a_real_anchor"/>kept</para>'
        '<para><anchor id="apage_1md_other"/>text keeps the para</para>'
        '<para><anchor id="md_notes_1autotoc_md12"/></para>'
        '<para><anchor id="apage_1autotoc_md_by_hand"/>kept too</para>'
    )
    assert strip_markdown_file_anchors(root) is True
    text = etree.tostring(root, encoding='unicode')
    assert 'md_src_2macro__refs' not in text
    assert 'md_other' not in text
    assert 'autotoc_md12' not in text  # run-order-dependent counter
    assert '<para>text keeps the para</para>' in text
    assert '<anchor id="apage_1a_real_anchor"/>kept' in text
    assert '<anchor id="apage_1autotoc_md_by_hand"/>kept too' in text  # only the numbered form is doxygen's
    assert text.count('<para>') == 3  # the two emptied paras are gone


def test_normalize_tagfile_drops_synthetic_markdown_docanchors():
    from poxy import xml_utils
    from poxy.pipeline.xml import normalize_tagfile

    root = xml_utils.read(
        '<tagfile>'
        '<compound kind="page"><name>macro_refs</name><filename>macro_refs.html</filename>'
        '<docanchor file="macro_refs.html" title="src/macro_refs.md">md_src_2macro__refs</docanchor>'
        '<docanchor file="macro_refs.html" title="A real section">real_section</docanchor>'
        '</compound>'
        '</tagfile>'
    )
    assert normalize_tagfile(root) is True
    anchors = [d.text for d in root.iter('docanchor')]
    assert anchors == ['real_section']


def test_read_index_define_names(tmp_path):
    from poxy.pipeline.xml import read_index_define_names

    (tmp_path / 'index.xml').write_text(
        '<doxygenindex>'
        '<compound kind="file" refid="code_8h"><name>code.h</name>'
        '<member kind="define" refid="code_8h_1aBEEF"><name>M</name></member>'
        '<member kind="enum" refid="code_8h_1aDEAD"><name>e</name></member>'
        '</compound>'
        '</doxygenindex>',
        encoding='utf-8',
    )
    assert read_index_define_names(tmp_path) == {'M'}
    assert read_index_define_names(tmp_path / 'nonexistent') == set()


@pytest.mark.parametrize(
    'text,name',
    [
        ("explicit link request to 'M' could not be resolved", 'M'),
        ("explicit link request to `M' could not be resolved", 'M'),
    ],
)
def test_unresolvable_define_link_warning_regex(text, name):
    from poxy import run

    m = run._unresolvable_define_link.search(f'file.md:3: {text}')
    assert m is not None and m[1] == name


@pytest.mark.parametrize(
    'text,name',
    [
        ("unable to resolve reference to 'M' for \\ref command", 'M'),
        ("unable to resolve reference to `M' for \\ref command", 'M'),
    ],
)
def test_unresolvable_define_ref_warning_regex(text, name):
    from poxy import run

    m = run._unresolvable_define_ref.search(f'file.md:3: {text}')
    assert m is not None and m[1] == name


# ----------------------------------------------------------------------------------------------------------------------
# run (m.css failure diagnosis)
# ----------------------------------------------------------------------------------------------------------------------

_MCSS_PARSE_CRASH_STDERR = """WARNING:root:rpcc.xml: inline code has multiple lines, fallback to a code block
WARNING:root:rpcc.xml: no filename attribute in <programlisting>, assuming C++
Traceback (most recent call last):
  File ".../doxygen.py", line 4249, in run
    parsed = parse_xml(state, file)
  File ".../doxygen.py", line 1939, in parse_toplevel_desc
    parsed = parse_desc_internal(state, element)
  File ".../doxygen.py", line 1491, in parse_desc_internal
    content = parse_inline_desc(state, i).strip()
  File ".../doxygen.py", line 1971, in parse_inline_desc
    parsed = parse_desc_internal(state, element, trim=False)
  File ".../doxygen.py", line 839, in parse_desc_internal
    assert element.tag in ['para', '{http://mcss.mosra.cz/doxygen/}div']
AssertionError"""


# an AssertionError inside the same parser functions but on an unrelated assert (e.g. a poxy
# normalisation gap) must NOT be misdiagnosed as malformed block-in-inline markup
_MCSS_UNRELATED_ASSERT_STDERR = """Traceback (most recent call last):
  File ".../doxygen.py", line 4249, in run
    parsed = parse_xml(state, file)
  File ".../doxygen.py", line 1939, in parse_toplevel_desc
    parsed = parse_desc_internal(state, element)
  File ".../doxygen.py", line 836, in parse_desc_internal
    assert not parsed.section
AssertionError"""


def test_diagnose_mcss_failure_recognises_block_in_inline_crash_and_hints_file():
    from poxy import run

    msg = run.diagnose_mcss_failure(_MCSS_PARSE_CRASH_STDERR)
    assert msg is not None
    assert "last working on 'rpcc.xml'" in msg
    assert 'block-level element' in msg
    assert 'bug-report' in msg


def test_diagnose_mcss_failure_recognises_crash_without_named_file():
    from poxy import run

    stderr = '\n'.join(line for line in _MCSS_PARSE_CRASH_STDERR.splitlines() if not line.startswith('WARNING:root:'))
    msg = run.diagnose_mcss_failure(stderr)
    assert msg is not None
    assert 'm.css crashed' in msg
    assert 'last working on' not in msg


@pytest.mark.parametrize(
    'stderr',
    [
        '',
        'WARNING:root:rpcc.xml: some warning but no crash',
        "Traceback (most recent call last):\n  File 'x'\nKeyError: 'foo'",
        _MCSS_UNRELATED_ASSERT_STDERR,
    ],
)
def test_diagnose_mcss_failure_ignores_unrelated_output(stderr):
    from poxy import run

    assert run.diagnose_mcss_failure(stderr) is None


# ----------------------------------------------------------------------------------------------------------------------
# config.PostBuild
# ----------------------------------------------------------------------------------------------------------------------


def test_post_build_absent_is_empty():
    assert config.PostBuild(None).commands == []
    assert config.PostBuild({}).commands == []


def test_post_build_flattens_entries_and_applies_defaults():
    pb = config.PostBuild(
        {
            'post': [
                {'commands': ['echo hi', ['python', 'p.py']]},
                {
                    'commands': ['deploy'],
                    'shell': True,
                    'working_directory': 'config',
                    'allow_failure': True,
                    'timeout': 30,
                },
            ]
        }
    )
    assert len(pb.commands) == 3
    assert pb.commands[0] == dict(
        raw='echo hi', argv=None, shell=False, working_directory='output', allow_failure=False, timeout=None
    )
    assert pb.commands[1]['argv'] == ['python', 'p.py'] and pb.commands[1]['raw'] is None
    assert pb.commands[2] == dict(
        raw='deploy', argv=None, shell=True, working_directory='config', allow_failure=True, timeout=30.0
    )


# ----------------------------------------------------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------------------------------------------------

_AWKWARD_TITLES = (
    'Hello, World!',
    'Version 1.2 released',
    'Grüße aus Finnland',
    'He said "hi"',
    'back\\slash',
    '日本語のタイトル',
    '🎉 party',
    '🎉',
    '...',
    '!!!',
    '   spaces   ',
    'C++20 concepts',
    'a/b/c',
    '2024 in review',
    'blog',
)

_POST_DATE = datetime.date(2026, 1, 15)


@pytest.mark.parametrize('title', _AWKWARD_TITLES)
def test_blog_post_stem_is_always_parseable(title):
    stem = blog_post_stem(_POST_DATE, title)
    assert re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}_[a-z0-9_]+', stem)
    # the directory form takes its name from the stem, and Path.stem would truncate at a '.'
    assert Path(stem).stem == stem
    assert Path(rf'{stem}.md').stem == stem
    date, title_part = blog.parse_post_stem(stem)
    assert date == _POST_DATE
    assert title_part


@pytest.mark.parametrize('title', ['日本語のタイトル', '🎉', '...', '!!!', '- - -'])
def test_blog_post_stem_falls_back_when_nothing_survives_slugification(title):
    assert blog_post_stem(_POST_DATE, title) == '2026-01-15_post'


def test_blog_post_stem_uses_the_given_date():
    assert blog_post_stem(datetime.date(1999, 3, 7), 'Party like it is') == '1999-03-07_party_like_it_is'


@pytest.mark.parametrize(
    'in_directory,titles,expected',
    [
        (False, ['日本語', '🎉', '...'], ['2026-01-15_post.md', '2026-01-15_post_2.md', '2026-01-15_post_3.md']),
        (True, ['A', 'B', 'Index', '🎉'], [f'2026-01-15/{n}.md' for n in ('index', 'b', 'post', 'post_2')]),
        # only a post with the same name can be overwritten
        (False, ['A', 'B', 'A'], ['2026-01-15_a.md', '2026-01-15_b.md', '2026-01-15_a.md']),
    ],
)
def test_blog_post_path_of_more_than_one_post_on_a_day(tmp_path, in_directory, titles, expected):
    paths = []
    for title in titles:
        path = blog_post_path(tmp_path, _POST_DATE, title, in_directory)
        path.parent.mkdir(exist_ok=True)
        path.touch()
        paths.append(path.relative_to(tmp_path).as_posix())
    assert paths == expected


@pytest.mark.parametrize(
    'value',
    ['plain', 'He said "hi"', 'back\\slash', 'both " and \\', 'tab\there', 'bell\x07', 'Grüße', '日本語', '+++'],
)
def test_toml_string_round_trips(value):
    assert utils.toml.loads(rf'title = {toml_string(value)}')['title'] == value


def test_blog_post_front_matter_minimal_is_title_only():
    assert blog_post_front_matter('Hello, World!') == '+++\ntitle = "Hello, World!"\n+++\n'


def test_blog_post_front_matter_emits_every_optional_field():
    assert blog_post_front_matter('Hello', date=_POST_DATE, draft=True, tags=['c++', 'parsing']).splitlines() == [
        '+++',
        'title = "Hello"',
        'date = 2026-01-15',
        'draft = true',
        'tags = ["c++", "parsing"]',
        '+++',
    ]


@pytest.mark.parametrize(
    'kwargs,absent', [(dict(date=None), 'date'), (dict(draft=False), 'draft'), (dict(tags=[]), 'tags')]
)
def test_blog_post_front_matter_omits_optional_fields(kwargs, absent):
    assert absent not in blog_post_front_matter('Hello', **kwargs)


@pytest.mark.parametrize('title', _AWKWARD_TITLES)
def test_blog_post_front_matter_round_trips_with_an_empty_body(title):
    text = blog_post_front_matter(title, date=_POST_DATE, draft=True, tags=['c++', 'a b'])
    front_matter, body = blog.split_front_matter(text)
    assert body == ''
    assert front_matter is not None
    data = blog.front_matter_schema.validate(utils.toml.loads(front_matter))
    assert data['title'] == title.strip()
    assert data['date'] == _POST_DATE
    assert data['draft'] is True
    assert data['tags'] == ['c++', 'a b']


@pytest.mark.parametrize(
    'value,expected', [(None, []), ('', []), ('   ', []), ('a', ['a']), ('a,b', ['a', 'b']), (' a , ,b , ', ['a', 'b'])]
)
def test_split_tag_list(value, expected):
    assert split_tag_list(value) == expected


def test_split_config_and_title_treats_a_lone_argument_as_the_title(tmp_path):
    assert split_config_and_title(None, None) == (None, None)
    assert split_config_and_title('Hello, World!', None) == (None, 'Hello, World!')
    assert split_config_and_title(str(tmp_path), 'Hello') == (str(tmp_path), 'Hello')


def test_split_config_and_title_recognises_a_lone_config_path(tmp_path):
    cfg = tmp_path / 'poxy.toml'
    cfg.write_text('name = "x"\n', encoding='utf-8')
    assert split_config_and_title(str(tmp_path), None) == (str(tmp_path), None)
    assert split_config_and_title(str(cfg), None) == (str(cfg), None)


def test_resolve_config_path_accepts_a_file_or_a_containing_directory(tmp_path):
    docs = tmp_path / 'docs'
    docs.mkdir()
    cfg = docs / 'poxy.toml'
    cfg.write_text('name = "x"\n', encoding='utf-8')
    assert resolve_config_path(str(cfg)) == cfg
    assert resolve_config_path(str(docs)) == cfg
    assert resolve_config_path(str(tmp_path)) == cfg  # docs/poxy.toml is one of the search candidates


def test_resolve_config_path_errors_on_a_directory_without_a_config(tmp_path):
    with pytest.raises(utils.Error, match=r'no poxy.toml found'):
        resolve_config_path(str(tmp_path))
    with pytest.raises(utils.Error, match=r'did not exist'):
        resolve_config_path(str(tmp_path / 'nope'))


def test_resolve_config_path_searches_upwards_from_cwd(tmp_path, monkeypatch):
    cfg = tmp_path / 'poxy.toml'
    cfg.write_text('name = "x"\n', encoding='utf-8')
    nested = tmp_path / 'src' / 'deep'
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    assert resolve_config_path(None) == cfg


def test_resolve_blog_dir_defaults_to_cwd_when_there_is_no_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert resolve_blog_dir(None) == Path(Path.cwd(), 'blog')


def test_resolve_blog_dir_is_relative_to_the_config_file(tmp_path):
    docs = tmp_path / 'docs'
    docs.mkdir()
    cfg = docs / 'poxy.toml'
    cfg.write_text('name = "x"\n', encoding='utf-8')
    assert resolve_blog_dir(cfg) == Path(docs, 'blog')
    cfg.write_text('[blog]\ndir = "posts"\n', encoding='utf-8')
    assert resolve_blog_dir(cfg) == Path(docs, 'posts')
    cfg.write_text(rf'[blog]{chr(10)}dir = "{tmp_path.as_posix()}/elsewhere"{chr(10)}', encoding='utf-8')
    assert resolve_blog_dir(cfg) == Path(tmp_path, 'elsewhere')


def test_resolve_blog_dir_reports_malformed_config(tmp_path):
    cfg = tmp_path / 'poxy.toml'
    cfg.write_text('this is not toml\n', encoding='utf-8')
    with pytest.raises(utils.Error, match=r'could not parse'):
        resolve_blog_dir(cfg)


def test_poxyblog_version_exits_zero():
    result = subprocess.run(
        [sys.executable, '-c', 'from poxy import main_blog_post; main_blog_post()', '--version'],
        capture_output=True,
        encoding='utf-8',
        timeout=60,
        cwd=POXY_MAIN.parent,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == VERSION_STRING


def test_help_lists_the_squash_patches_default_once(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['poxy', '--help'])
    with pytest.raises(SystemExit) as excinfo:
        main(invoker=False)
    assert excinfo.value.code == 0
    assert ' '.join(capsys.readouterr().out.split()).count('(default: True)') == 1


@pytest.mark.parametrize('threads', [None, 0, -3, 4])
def test_thread_count_survives_an_unknown_cpu_count(monkeypatch, threads):
    monkeypatch.setattr(os, 'cpu_count', lambda: None)
    assert project.thread_count(threads) == 1


def test_thread_count_defaults_to_and_is_capped_at_the_cpu_count(monkeypatch):
    monkeypatch.setattr(os, 'cpu_count', lambda: 8)
    assert [project.thread_count(t) for t in (None, 0, -1, 3, '5', 8, 50)] == [8, 8, 8, 3, 5, 8, 8]
