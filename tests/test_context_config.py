#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for Context config parsing (project.Context.__read_config).

These build a Context directly from a rich poxy.toml - no Doxygen, no m.css - and assert the derived
attributes for each config section. They give the per-section config logic real coverage (most of these
sections are not exercised by the end-to-end snapshot projects), protecting it against regressions when
__read_config is refactored.
"""

import datetime
import os
import re
import shutil
from pathlib import Path

import pytest
from utils import make_context

from poxy import doxygen
from poxy.config import find_config
from poxy.defaults import Defaults
from poxy.project import cached_tagfile_path
from poxy.schemas import SchemaError
from poxy.utils import Error, WarningTreatedAsError

RICH_TOML = """
name = 'Rich'
author = 'Somebody'
description = 'desc'
cpp = 17
theme = 'light'
github = 'marzer/poxy'
gitlab = 'gl/poxy'
sponsor = 'marzer'
twitter = 'marzer'
navbar = ['files', 'github']
license = ['MIT', 'https://opensource.org/license/mit']
inline_namespaces = ['foo::detail']
excluded_symbols = ['foo::secret']
favicon = 'favicon.png'
logo = 'logo.svg'
stylesheets = ['style.css']
scripts = ['script.js']
extra_files = ['extra/note.txt']
changelog = 'CHANGELOG.md'
main_page = 'readme.md'
robots = false
jquery = true
generate_tagfile = true
internal_docs = true
private_repo = true
dot = true
show_includes = false
html_header = '<meta name="x" content="y">'

[badges]
'X' = ['https://img.shields.io/badge/x-y-blue', 'https://example.com']
[aliases]
'myalias' = 'bar'
[autolinks]
'\\bWidget\\b' = 'https://example.com/widget'
[meta_tags]
'keywords' = 'cpp'
[macros]
'CUSTOM' = 1
[defines]
'LEGACY' = 2
[code_blocks]
types = ['MyType']
macros = ['MY_MACRO']
[tagfiles]
'https://example.com/x.tag.xml' = 'https://example.com/'
[sources]
recursive_paths = ['src']
strip_paths = ['src']
[images]
paths = ['images']
[examples]
paths = ['examples']
[pages.coverage]
title = 'Coverage'
content = 'coverage'
[pages.bench]
title = 'Benchmarks'
url = 'https://example.com/bench'
navbar = false
[pages.'API Reference']
content = 'api.html'
layout = 'inline'
height = '40rem'
[pages.optional]
content = 'not-generated-this-build'
required = false
"""


@pytest.fixture(scope='module')
def ctx(tmp_path_factory):
    d = tmp_path_factory.mktemp('rich')
    (d / 'src').mkdir()
    (d / 'src' / 'a.hpp').write_text('#pragma once\nnamespace foo { struct widget {}; }\n')
    (d / 'extra').mkdir()
    (d / 'images').mkdir()
    (d / 'images' / 'pic.png').write_bytes(b'x')
    (d / 'examples').mkdir()
    (d / 'examples' / 'ex.cpp').write_text('int main(){}\n')
    for name in ('favicon.png', 'logo.svg', 'style.css', 'script.js'):
        (d / name).write_bytes(b'x')
    (d / 'extra' / 'note.txt').write_bytes(b'x')
    (d / 'coverage').mkdir()
    (d / 'coverage' / 'index.html').write_text('<h1>cov</h1>\n')
    (d / 'api.html').write_text('<h1>api</h1>\n')
    (d / 'CHANGELOG.md').write_text('# Changes\n')
    (d / 'readme.md').write_text('# Home\n')
    return make_context(d, RICH_TOML)


def test_metadata(ctx):
    assert ctx.name == 'Rich'
    assert ctx.author == 'Somebody'
    assert ctx.description == 'desc'


def test_cpp_coerced_to_full_year(ctx):
    assert ctx.cpp == 2017


def test_theme(ctx):
    assert ctx.theme == 'light'


def test_license(ctx):
    assert ctx.license == {'spdx': 'MIT', 'uri': 'https://opensource.org/license/mit'}


def test_inline_namespaces_and_excluded_symbols(ctx):
    assert 'foo::detail' in ctx.inline_namespaces
    assert any('foo::secret' in str(s) for s in ctx.excluded_symbols)


def test_flags(ctx):
    assert ctx.robots is False
    assert ctx.generate_tagfile is True
    assert ctx.internal_docs is True
    assert ctx.private_repo is True
    # 'dot = true' only survives when graphviz is actually installed, so this one tracks the host
    assert ctx.dot is (shutil.which('dot') is not None)
    assert ctx.show_includes is False


def test_html_header(ctx):
    assert ctx.html_header == '<meta name="x" content="y">'


def test_custom_pages(ctx):
    pages = {p['id']: p for p in ctx.custom_pages}
    # the 'API Reference' key is sanitised into a valid page id; the 'optional' page is skipped because
    # its content does not exist and required = false
    assert set(pages) == {'coverage', 'bench', 'api_reference'}

    cov = pages['coverage']
    assert cov['title'] == 'Coverage'
    assert cov['navbar'] is True  # default
    assert cov['content_src'] is not None and cov['content_src'].is_dir()

    bench = pages['bench']
    assert bench['navbar'] is False
    assert bench['content_src'] is None  # url-based: nothing bundled

    api = pages['api_reference']
    assert api['content_src'] is not None and api['content_src'].name == 'api.html'


def test_custom_pages_navbar_links(ctx):
    navbar_html = ' '.join(ctx.navbar)
    assert 'coverage.html' in navbar_html  # navbar = true
    assert 'api_reference.html' in navbar_html  # navbar defaults to true
    assert 'bench.html' not in navbar_html  # navbar = false


def test_assets_resolved(ctx):
    assert ctx.favicon is not None
    assert ctx.logo is not None
    assert Path(ctx.favicon).name == 'favicon.png'
    assert Path(ctx.logo).name == 'logo.svg'
    assert any(str(s).endswith('style.css') for s in ctx.stylesheets)
    assert any(str(s).endswith('script.js') for s in ctx.scripts)
    assert 'note.txt' in ctx.extra_files
    assert ctx.changelog is not None
    assert ctx.main_page is not None


def test_macros_merge_defines_and_custom(ctx):
    # macro values are stringified for doxygen's PREDEFINED
    assert str(ctx.macros['CUSTOM']) == '1'
    assert str(ctx.macros['LEGACY']) == '2'  # legacy [defines] folded into macros


def test_aliases_include_custom(ctx):
    # regression: user-defined aliases used to be silently dropped (dead code after a raise)
    assert ctx.aliases['myalias'] == 'bar'


def test_autolinks_include_custom(ctx):
    assert any('example.com/widget' in str(v) for _, v in ctx.autolinks)


def test_meta_tags(ctx):
    assert ctx.meta_tags['keywords'] == 'cpp'


def test_navbar_maps_github_to_repo_and_adds_sponsor(ctx):
    assert 'repo' in ctx.navbar
    assert 'sponsor' in ctx.navbar


def test_badges_include_custom(ctx):
    assert any(b[0] == 'X' for b in ctx.badges)


def test_code_blocks_include_custom(ctx):
    assert 'MyType' in ctx.code_blocks.types
    assert 'MY_MACRO' in ctx.code_blocks.macros


def test_images_and_examples_paths(ctx):
    assert any(str(p).endswith('images/pic.png') or str(p).endswith('images') for p in ctx.images.paths)
    assert any('examples' in str(p) for p in ctx.examples.paths)


def test_tagfiles_record_uri_unresolved(ctx):
    assert any('example.com/x.tag.xml' in str(k) for k in ctx.tagfiles)
    assert ctx.unresolved_tagfiles is True


@pytest.mark.parametrize('cpp', ["'c++20'", "'latest'", "'2024'", '-20'])
def test_an_unknown_cpp_version_is_an_error(tmp_path, cpp):
    with pytest.raises(Error, match='is not a valid cpp standard version'):
        make_context(tmp_path, f'cpp = {cpp}\n')


@pytest.mark.parametrize('cpp,expected', [("'20'", 2020), ('98', 1998), ('2003', 2003), ("'023'", 2023)])
def test_known_cpp_versions(tmp_path, cpp, expected):
    assert make_context(tmp_path, f'cpp = {cpp}\n').cpp == expected


def test_malformed_toml_is_reported_against_the_config_file(tmp_path):
    with pytest.raises(Error, match=r'could not parse .*poxy\.toml'):
        make_context(tmp_path, "name = 'p\n")


@pytest.mark.parametrize(
    'config,option',
    [
        ("[autolinks]\n'(' = 'https://example.com'\n", 'autolinks'),
        ("[code_blocks]\ntypes = '('\n", 'code_blocks.types'),
        ("[code_blocks]\nfunctions = ['ok', 'a)|(b']\n", 'code_blocks.functions'),
        ("[sources]\npaths = '.'\nignore = '('\n", 'sources.ignore'),
        ("[examples]\npaths = '.'\nignore = '*'\n", 'examples.ignore'),
    ],
)
def test_an_invalid_regular_expression_names_its_option(tmp_path, config, option):
    with pytest.raises(Error, match=rf'^{re.escape(option)}: .*not a valid regular expression'):
        make_context(tmp_path, config)


@pytest.mark.parametrize('arg,option', [('html_include', '--ppinclude'), ('html_exclude', '--ppexclude')])
def test_an_invalid_regular_expression_names_its_command_line_option(tmp_path, arg, option):
    with pytest.raises(Error, match=rf'^{option}: .*not a valid regular expression'):
        make_context(tmp_path, **{arg: '('})


@pytest.mark.parametrize('option', ['name', 'author', 'description', 'github', 'site_url', 'html_header'])
def test_a_string_option_with_the_wrong_type_is_named(tmp_path, option):
    with pytest.raises(SchemaError, match=f'^{option}: expected string$'):
        make_context(tmp_path, f'{option} = 5\n')


@pytest.mark.parametrize(
    'config,message',
    [
        ("theme = 'blue'", "theme: expected 'auto', 'dark', 'light' or 'custom'"),
        ("sidebar = 'x'", "sidebar: 'x' should be instance of 'bool'"),
        ('main_page = 5', 'main_page: expected string or boolean'),
        ("license = ['a', 'b', 'c']", 'license: expected string or array of 2 strings'),
        ("[blog]\ndir = ''", 'blog.dir: value cannot be blank'),
        ("[blog]\nid = 'my blog'", "blog.id: expected letters, digits, '_', '-' and '.' only"),
        ("[macros]\n'A' = 1.5", 'macros.A: expected string, integer or boolean'),
        ("[implementation_headers]\n'a.h' = 5", 'implementation_headers.a.h: expected string or array of strings'),
        ("[pages.x]\nlayout = 'wide'", "pages.x.layout: expected 'full' or 'inline'"),
        ("[[post]]\ncommands = 'x'", "post.commands: 'x' should be instance of 'list'"),
        ('[[post]]\ncommands = [5]', 'post.commands: expected string'),
        ("[[post]]\ncommands = ['']", 'post.commands: value cannot be blank'),
        ("[[post]]\ncommands = ['x']\ntimeout = 'y'", 'post.timeout: expected integer or float'),
    ],
)
def test_a_schema_error_is_one_line_that_names_the_option(tmp_path, config, message):
    with pytest.raises(SchemaError) as err:
        make_context(tmp_path, config + '\n')
    assert str(err.value) == message


@pytest.mark.parametrize('table', ['sources', 'images', 'examples'])
@pytest.mark.parametrize('option', ['paths', 'recursive_paths'])
def test_a_missing_input_names_its_option(tmp_path, table, option):
    with pytest.raises(Error, match=rf'^{table}\.{option}: .*missing.* did not exist'):
        make_context(tmp_path, f"[{table}]\n{option} = 'missing'\n")


@pytest.mark.parametrize(
    'option', ['logo', 'favicon', 'stylesheets', 'scripts', 'extra_files', 'main_page', 'changelog']
)
def test_a_missing_asset_names_its_option(tmp_path, option):
    with pytest.raises(Error, match=rf'^{option}: .*missing\.x did not exist or was not a file'):
        make_context(tmp_path, f"{option} = 'missing.x'\n")


@pytest.mark.parametrize('favicon', ["favicon = 'favicon.ico'\n", ''])
def test_a_file_can_be_named_by_two_options(tmp_path, favicon):
    (tmp_path / 'favicon.ico').write_bytes(b'x')
    ctx = make_context(tmp_path, f"{favicon}extra_files = ['favicon.ico']\n")
    assert ctx.extra_files == {'favicon.ico': tmp_path / 'favicon.ico'}


def test_two_files_with_the_same_name_are_an_error(tmp_path):
    for dir in ('a', 'b'):
        (tmp_path / dir).mkdir()
        (tmp_path / dir / 'x.css').write_text('')
    with pytest.raises(Error, match=r'Multiple files with the name x\.css'):
        make_context(tmp_path, "extra_files = ['a/x.css', 'b/x.css']\n")


@pytest.mark.parametrize('path', ['project', 'project/docs', 'project/docs/poxy.toml'])
def test_find_config(tmp_path, path):
    config = tmp_path / 'project/docs/poxy.toml'
    config.parent.mkdir(parents=True)
    config.write_text('')
    assert find_config(tmp_path / path) == config


@pytest.mark.parametrize('path,message', [('missing', 'did not exist'), ('.', 'no poxy.toml found in')])
def test_find_config_reports_the_problem(tmp_path, path, message):
    with pytest.raises(Error, match=message):
        find_config(tmp_path / path)


def test_output_directories_of_one_config_have_different_temp_dirs(tmp_path):
    contexts = [make_context(tmp_path, output_dir=tmp_path / dir, temp_dir=None) for dir in ('a', 'b')]
    for ctx in contexts:
        ctx.temp_pages_dir.rmdir()
        ctx.temp_dir.rmdir()
    assert contexts[0].temp_dir != contexts[1].temp_dir


@pytest.mark.parametrize('html,xml', [(True, False), (False, True), (True, True)])
def test_only_the_output_of_this_build_is_deleted(tmp_path, html, xml):
    for dir in ('html', 'xml'):
        (tmp_path / dir).mkdir()
    ctx = make_context(tmp_path, "[sources]\nrecursive_paths = '.'\n", output_html=html, output_xml=xml)
    ctx.delete_previous_output()
    assert (tmp_path / 'html').exists() is not html
    assert (tmp_path / 'xml').exists() is not xml
    assert all(path.exists() for path in ctx.sources.paths)


def test_reading_the_config_does_not_delete_the_output(tmp_path):
    (tmp_path / 'html').mkdir()
    with pytest.raises(Error):
        make_context(tmp_path, 'nmae = 5\n')
    assert (tmp_path / 'html').exists()


@pytest.mark.parametrize(
    'ignore,expected', [('dir', {'.', 'a', 'a/b'}), ('^a/', {'.', 'a', 'dir'}), ('/b$', {'.', 'a', 'dir'})]
)
def test_ignore_matches_the_path_relative_to_the_config_file(tmp_path, ignore, expected):
    root = tmp_path / 'parent_dir'
    for dir in ('a/b', 'dir'):
        (root / dir).mkdir(parents=True)
    ctx = make_context(root, f"[images]\nrecursive_paths = '.'\nignore = '{ignore}'\n", temp_dir=tmp_path / 'temp')
    assert {path.relative_to(root).as_posix() for path in ctx.images.paths} == expected


def test_ignore_does_not_apply_to_generated_pages(tmp_path):
    write_post(tmp_path)
    ctx = make_context(tmp_path, "[sources]\npaths = '.'\nignore = ''\n[images]\nignore = 'blog'\n")
    assert ctx.temp_pages_dir / 'poxy_blog_index.dox' in ctx.sources.paths
    assert tmp_path / 'blog' in ctx.images.paths


@pytest.mark.parametrize(
    'cpp,expected',
    [(11, '201103L'), (14, '201402L'), (17, '201703L'), (20, '202002L'), (23, '202302L'), (26, '202611L')],
)
def test_the_value_of_cplusplus(tmp_path, cpp, expected):
    assert make_context(tmp_path, f'cpp = {cpp}\n').macros['__cplusplus'] == expected


@pytest.mark.parametrize('table', ['macros', 'defines'])
def test_a_macro_of_the_user_replaces_a_built_in_one(tmp_path, table):
    config = f"cpp = 20\n[{table}]\n__cplusplus = '1L'\n__cpp_concepts = true\n"
    ctx = make_context(tmp_path, config)
    assert (ctx.macros['__cplusplus'], ctx.macros['__cpp_concepts']) == ('1L', 'true')


def test_the_autolinks_of_the_user_are_first(tmp_path):
    ctx = make_context(tmp_path, "[autolinks]\n'X' = 'x.html'\n'Containers?' = 'y.html'\n")
    assert ctx.autolinks[:2] == (('Containers?', 'y.html'), ('X', 'x.html'))
    assert set(ctx.autolinks[2:]) == set(Defaults.autolinks.items())


@pytest.mark.parametrize(
    'license,badge',
    [
        ('GPL-3.0', 'gpl_3'),
        ('GPL-3.0-or-later', 'gpl_3'),
        ('GPL-2.0+', 'gpl_2'),
        ('LGPL-2.1-only', 'lgpl_2_1'),
        ('MIT', 'mit'),
    ],
)
def test_license_badge(tmp_path, license, badge):
    ctx = make_context(tmp_path, f"license = '{license}'\n")
    assert (license, f'poxy/poxy-badge-license-{badge}.svg', '') in ctx.badges


@pytest.mark.parametrize('enabled', [True, False])
def test_disabled_warnings_are_neither_shown_nor_errors(tmp_path, enabled):
    log = []
    config = f'main_page = true\n[warnings]\nenabled = {str(enabled).lower()}\n'
    (tmp_path / '.git').mkdir()
    make_context(tmp_path, config, logger=log.append)
    assert any('main_page' in line for line in log) is enabled
    if enabled:
        with pytest.raises(WarningTreatedAsError):
            make_context(tmp_path, config, treat_warnings_as_errors=True)
    else:
        make_context(tmp_path, config, treat_warnings_as_errors=True)


@pytest.mark.parametrize(
    'option,file,expected',
    [
        ('main_page', 'Readme.md', True),
        ('main_page', 'README.TXT', True),
        ('changelog', 'ChangeLog', True),
        ('changelog', 'Changes.rst', False),
    ],
)
def test_the_case_of_a_known_page_does_not_matter(tmp_path, option, file, expected):
    (tmp_path / '.git').mkdir()
    (tmp_path / file).write_text('# X\n')
    ctx = make_context(tmp_path, f'{option} = true\n')
    assert ctx.source_excludes == ({tmp_path / file} if expected else set())


def test_excluded_sources_have_no_parent_references(tmp_path):
    draft = write_post(tmp_path, front_matter='+++\ndraft = true\n+++\n\n')
    (tmp_path / 'README.md').write_text('# X\n')
    (tmp_path / 'docs').mkdir()
    config = "main_page = '../README.md'\n[blog]\ndir = '../blog'\n"
    assert make_context(tmp_path / 'docs', config).source_excludes == {tmp_path / 'README.md', draft}


def test_the_titles_of_generated_pages_have_no_doxygen_commands(tmp_path):
    write_post(tmp_path, front_matter='+++\ntags = ["@todo"]\n+++\n\n')
    config = "[blog]\ntitle = 'News @home'\n[pages.talks]\ntitle = 'Talks @CppCon'\nurl = 'https://a.b'\n"
    ctx = make_context(tmp_path, config)
    pages = [path.read_text(encoding='utf-8') for path in sorted(ctx.temp_pages_dir.iterdir())]
    assert len(pages) == 5
    for page in pages:
        assert page.startswith('/// @page ')
        assert '@' not in page.splitlines()[0].removeprefix('/// @page ')


def test_an_iframe_page_is_one_comment(tmp_path):
    ctx = make_context(tmp_path, '[pages.x]\ntitle = "*/ a\\nb"\nurl = "https://a.b/*/"\n')
    lines = (ctx.temp_pages_dir / 'poxy_page_x.dox').read_text(encoding='utf-8').splitlines()
    assert lines[0] == '/// @page x */ a b'
    assert all(line.startswith('///') for line in lines)


@pytest.mark.parametrize(
    'config,expected',
    [
        ("navbar = ['annotated', 'modules', 'classes']\n", ('groups', 'classes', 'theme')),
        ("navbar = ['repository', 'files']\ngithub = 'a/b'\n", ('repo', 'files', 'theme')),
        ("navbar = ['gitlab', 'github', 'files']\ngithub = 'a/b'\n", ('repo', 'files', 'theme')),
        ("navbar = ['fund', 'twitter', 'version', 'gitlab', 'files']\n", ('files', 'theme')),
        ("navbar = ['theme', 'default']\n", ('theme', *Defaults.navbar)),
        ("navbar = 'all'\ntwitter = 'x'\n", ('pages', *Defaults.navbar, 'theme', 'twitter')),
        ('navbar = []\n', ('theme',)),
        ("navbar = ['community', 'files']\n", ('files', 'theme')),
        ("navbar = ['files']\ncommunity = 'https://discord.gg/x'\n", ('files', 'community', 'theme')),
        ("navbar = ['community', 'files']\ncommunity = ['https://a.b']\n", ('community', 'files', 'theme')),
    ],
)
def test_navbar(tmp_path, config, expected):
    assert make_context(tmp_path, config).navbar == expected


def test_a_community_that_is_not_a_uri_is_an_error(tmp_path):
    with pytest.raises(Error, match="community: 'discord.gg/x' is not a URI"):
        make_context(tmp_path, "community = ['https://a.b', 'discord.gg/x']\n")


def test_two_pages_with_the_same_id_are_an_error(tmp_path):
    with pytest.raises(Error, match=r"'My Page'.*'my-page'.*my_page"):
        make_context(tmp_path, "[pages]\n'My Page' = { url = 'https://a.b' }\n'my-page' = { url = 'https://c.d' }\n")


def test_a_missing_local_tagfile_is_an_error(tmp_path):
    with pytest.raises(Error, match=r'^tagfiles: .*missing\.xml did not exist or was not a file'):
        make_context(tmp_path, "[tagfiles]\n'missing.xml' = 'https://example.com'\n")


def test_a_local_tagfile_is_relative_to_the_config_file(tmp_path):
    (tmp_path / 'a.xml').write_text('<tagfile/>')
    ctx = make_context(tmp_path, "[tagfiles]\n'a.xml' = 'https://example.com'\n")
    assert ctx.tagfiles[str(tmp_path / 'a.xml')] == (tmp_path / 'a.xml', 'https://example.com')


def test_cached_tagfiles_from_different_years_have_different_names():
    # 2025-12-29 is in the first week of 2026
    dates = [datetime.datetime(2025, 1, 1), datetime.datetime(2025, 12, 29)]
    assert len({cached_tagfile_path('https://example.com/x.xml', d) for d in dates}) == 2


@pytest.mark.parametrize('name', ['TCP/IP', 'a\\\\b', 'C: <x>?', '..'])
def test_the_tagfile_name_is_a_single_path_component(tmp_path, name):
    ctx = make_context(tmp_path, f'name = "{name}"\n')
    assert ctx.tagfile_path.parent == ctx.temp_dir
    assert re.fullmatch(r'[\w.]+\.tagfile\.xml', ctx.tagfile_path.name)


def test_the_tagfile_name_only_replaces_unsafe_characters(tmp_path):
    # other projects link to this file
    assert make_context(tmp_path, "name = 'my toml++'\n").tagfile_path.name == 'my_toml++.tagfile.xml'


def test_a_failed_context_deletes_its_temp_dir(tmp_path):
    with pytest.raises(Error):
        make_context(tmp_path, 'cpp = 1\n', cleanup=True)
    assert not (tmp_path / 'temp').exists()


def test_verbose_output_shows_the_configured_values(tmp_path, monkeypatch):
    monkeypatch.setattr(doxygen, 'path', lambda: Path('doxygen'))
    log = []
    config = "twitter = 'tweeter'\nsponsor = 'https://sponsor.me'\n[warnings]\nundocumented = true\n"
    make_context(tmp_path, config, verbose=True, logger=log.append)
    lines = [' '.join(line.split()) for line in log]
    assert 'Context.twitter: tweeter' in lines
    assert 'Context.sponsorship_uri: https://sponsor.me' in lines
    assert 'Context.warnings.undocumented: True' in lines


def write_post(tmp_path, name='2026-01-15_hello', front_matter=''):
    (tmp_path / 'blog').mkdir(exist_ok=True)
    path = tmp_path / 'blog' / f'{name}.md'
    path.write_text(f'{front_matter}# Hello\n\nProse.\n')
    return path


def test_a_draft_is_hidden_from_doxygen(tmp_path):
    draft = write_post(tmp_path, front_matter='+++\ndraft = true\n+++\n\n')
    ctx = make_context(tmp_path, "[sources]\nrecursive_paths = ['.']\n")
    assert ctx.blog_posts == []
    assert draft in ctx.source_excludes


BLOG_LINK = '<a href="blog.html">Blog</a>'


def test_the_blog_link_is_placed_by_hand(tmp_path):
    write_post(tmp_path)
    ctx = make_context(tmp_path, "navbar = ['files', 'blog', 'classes']\ntheme = 'custom'\n[blog]\nnavbar = false\n")
    assert ctx.navbar == ('files', BLOG_LINK, 'classes')


def test_the_blog_link_is_appended_by_default(tmp_path):
    write_post(tmp_path)
    ctx = make_context(tmp_path, "navbar = ['blog', 'files', 'classes']\ntheme = 'custom'\n")
    assert ctx.navbar == ('files', 'classes', BLOG_LINK)


def test_all_navbar_links_does_not_override_the_blog_navbar_option(tmp_path):
    write_post(tmp_path)
    ctx = make_context(tmp_path, "navbar = 'all'\n[blog]\nnavbar = false\n")
    assert BLOG_LINK not in ctx.navbar


@pytest.mark.parametrize('navbar', ["['files']", "['files', 'blog']"])
def test_the_navbar_has_no_blog_link_without_posts(tmp_path, navbar):
    ctx = make_context(tmp_path, f"navbar = {navbar}\ntheme = 'custom'\n[blog]\nnavbar = false\n")
    assert ctx.navbar == ('files',)


def test_a_directory_post_with_no_title_anywhere_is_an_error(tmp_path):
    # the file form always has a name part to fall back on; index.md in a date directory does not
    (tmp_path / 'blog' / '2026-01-15').mkdir(parents=True)
    (tmp_path / 'blog' / '2026-01-15' / 'index.md').write_text('Just prose, no heading.\n')
    with pytest.raises(Error, match='no title'):
        make_context(tmp_path)


def test_a_post_url_follows_its_file_name_not_its_title(tmp_path):
    (tmp_path / 'blog').mkdir()
    (tmp_path / 'blog' / '2026-01-15_hello.md').write_text('# Something Else Entirely\n\nProse.\n')
    ctx = make_context(tmp_path)
    assert set(ctx.blog_pages) == {'blog_2026_01_15_hello.html'}
    assert ctx.blog_pages['blog_2026_01_15_hello.html']['title'] == 'Something Else Entirely'


def test_a_day_directory_puts_its_index_on_the_bare_date(tmp_path):
    (tmp_path / 'blog' / '2026-01-15').mkdir(parents=True)
    (tmp_path / 'blog' / '2026-01-15' / 'index.md').write_text('# Hello\n\nProse.\n')
    (tmp_path / 'blog' / '2026-01-15' / 'second.md').write_text('# Second\n\nProse.\n')
    ctx = make_context(tmp_path)
    assert set(ctx.blog_pages) == {'blog_2026_01_15.html', 'blog_2026_01_15_second.html'}


def test_front_matter_slug_still_overrides_the_file_name(tmp_path):
    (tmp_path / 'blog').mkdir()
    (tmp_path / 'blog' / '2026-01-15_hello.md').write_text('+++\nslug = "pinned"\n+++\n\n# Hello\n\nProse.\n')
    ctx = make_context(tmp_path)
    assert set(ctx.blog_pages) == {'blog_2026_01_15_pinned.html'}


def test_generated_pages_are_named_individually_in_the_sources(tmp_path):
    # doxygen applies FILE_PATTERNS to a directory but not to a file handed to it explicitly, so the
    # generated pages have to be named one by one: this list omits '*.dox' and must not lose the blog
    (tmp_path / 'blog').mkdir()
    (tmp_path / 'blog' / '2026-01-15_hello.md').write_text('# Hello\n\nProse.\n')
    ctx = make_context(tmp_path, "name = 'p'\n\n[sources]\npatterns = ['*.md']\n")
    assert ctx.sources.patterns == {'*.md'}  # the user's list is left exactly as written
    generated = sorted(f for f in ctx.temp_pages_dir.iterdir() if f.is_file())
    assert [f.name for f in generated] == ['poxy_blog_blog_2026_01_15_hello.dox', 'poxy_blog_index.dox']
    assert set(generated) <= set(ctx.sources.paths)


def test_theme_can_follow_the_system(tmp_path):
    assert make_context(tmp_path, "theme = 'auto'\n").theme == 'auto'


def test_accent_is_the_default_unless_configured(tmp_path):
    ctx = make_context(tmp_path)
    assert ctx.accent is None
    assert ctx.accent_style == ''


def test_accent_sets_the_chroma_and_the_hue(tmp_path):
    ctx = make_context(tmp_path, "accent = '#5b9dd9'\n")
    assert ctx.accent_style == '<style>:root { --poxy-accent-chroma: 0.112; --poxy-accent-hue: 247.6; }</style>\n'


@pytest.mark.parametrize('value', ['red', '#12', '#gggggg', 'rgb(1, 2, 3)'])
def test_accent_rejects_other_notations(tmp_path, value):
    with pytest.raises(Error, match='accent'):
        make_context(tmp_path, f"accent = '{value}'\n")


@pytest.mark.parametrize('config,expected', [('', True), ('sidebar = true\n', True), ('sidebar = false\n', False)])
def test_sidebar(tmp_path, config, expected):
    assert make_context(tmp_path, config).sidebar is expected


@pytest.mark.parametrize(
    'sources,expected',
    [
        ("recursive_paths = 'include'\npaths = ['docs', 'src/a.h']", ['include', 'docs', 'src']),
        ("recursive_paths = 'include'\nstrip_paths = '.'", []),
        ("recursive_paths = 'include'\nstrip_paths = []", []),
    ],
)
def test_the_source_directories_are_stripped_from_includes_by_default(tmp_path, sources, expected):
    for dir in ('include/lib', 'docs', 'src'):
        (tmp_path / dir).mkdir(parents=True)
    (tmp_path / 'src' / 'a.h').write_text('#pragma once\n', encoding='utf-8')
    ctx = make_context(tmp_path, f'[sources]\n{sources}\n')
    assert sorted(ctx.sources.include_roots) == sorted(f'{(tmp_path / path).as_posix()}/' for path in expected)


@pytest.mark.skipif(os.name == 'nt', reason='symlinks need administrator rights')
def test_the_temp_directory_has_no_symlinks(tmp_path):
    (tmp_path / 'real').mkdir()
    (tmp_path / 'link').symlink_to(tmp_path / 'real')
    assert make_context(tmp_path, temp_dir=tmp_path / 'link' / 'temp').temp_dir == tmp_path / 'real' / 'temp'


@pytest.mark.parametrize(
    'config,option',
    [
        ("[code_blocks]\nstring_literals = 'sv'\n", 'code_blocks.string_literals'),
        ("[code_blocks]\nnumeric_literals = ['_m', '_s']\n", 'code_blocks.numeric_literals'),
        ("[defines]\n'X' = 1\n", 'defines'),
        ("[macros]\n'X' = 1\n[code_blocks]\nmacros = 'Y'\n", None),
    ],
)
def test_deprecated_options_give_a_warning_that_is_never_an_error(tmp_path, config, option):
    log = []
    make_context(tmp_path, config, logger=log.append, treat_warnings_as_errors=True)
    warnings = [line for line in log if 'this option is deprecated' in line]
    assert len(warnings) == (option is not None)
    assert all(f'{option}: ' in line for line in warnings)


@pytest.mark.parametrize('old', ['a', 'a/b.html', 'a.html#', 'https://example.com/a.html'])
def test_a_redirect_from_something_that_is_not_a_page_is_an_error(tmp_path, old):
    with pytest.raises(Error, match="^redirects: expected 'page.html' or 'page.html#anchor'"):
        make_context(tmp_path, f"[redirects]\n'{old}' = 'b.html'\n")
