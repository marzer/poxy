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
import re
import shutil
from pathlib import Path

import pytest
from utils import doxygen_available, make_context

from poxy.project import Context, cached_tagfile_path
from poxy.schemas import SchemaError
from poxy.utils import Error

# no doxygen is run, but Context resolves the binary while building itself
pytestmark = pytest.mark.skipif(not doxygen_available(), reason='doxygen not found on PATH')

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
    (d / 'poxy.toml').write_text(RICH_TOML)
    return Context(
        config_path=d / 'poxy.toml',
        output_dir=d,
        output_html=True,
        output_xml=False,
        threads=1,
        cleanup=False,
        verbose=False,
        logger=None,
        html_include=None,
        html_exclude=None,
        treat_warnings_as_errors=False,
        theme=None,  # take theme from config
        copy_assets=False,
        temp_dir=d / 'temp',
    )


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


def test_verbose_output_shows_the_configured_values(tmp_path):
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
