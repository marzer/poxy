#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Golden-output (convergence) tests.

Each tests/test_* project is built, its output sanitized, then compared file-by-file against the
canonical expected_html / expected_xml trees. Run `pytest --regenerate` to re-bless the goldens
(equivalent to `poxy --update-tests`).

The golden is poxy's *desired, version-independent* output. poxy exists to normalize away doxygen's
version-to-version differences, so CI runs these against the full doxygen matrix and expects every
version to reproduce the same golden. A divergence is a normalization gap in poxy, not a test to relax.

Requires doxygen on PATH; skipped automatically when it isn't found.
"""

import difflib
import shutil

import bs4
import pytest
from utils import TESTS_ROOT, doxygen_available, enumerate_test_projects, produce_outputs, run_poxy

from poxy.mdfilter import SENTINEL_LINK

pytestmark = pytest.mark.skipif(not doxygen_available(), reason='doxygen not found on PATH')

_PROJECTS = list(enumerate_test_projects())


def _bless(expected_dir, files: dict):
    expected_dir.mkdir(parents=True, exist_ok=True)
    for f in expected_dir.iterdir():
        if f.is_file():
            f.unlink()
    for name, text in files.items():
        with open(expected_dir / name, 'w', encoding='utf-8', newline='\n') as out:
            out.write(text)


def _diff(name, expected: str, actual: str) -> str:
    return '\n'.join(
        difflib.unified_diff(
            expected.splitlines(),
            actual.splitlines(),
            fromfile=f'expected/{name}',
            tofile=f'actual/{name}',
            lineterm='',
        )
    )


@pytest.fixture(scope='module', params=_PROJECTS, ids=[p.name for p, _ in _PROJECTS])
def _build(request, tmp_path_factory):
    """builds one project and returns (project_dir, {kind: {file: text}})."""
    project_dir, config = request.param
    return project_dir, produce_outputs(project_dir, config, tmp_path_factory.mktemp(project_dir.name))


# regenerate is first because it checks the doxygen version, and _build is slow
@pytest.mark.parametrize('kind', ('html', 'xml'))
def test_snapshot(regenerate, _build, kind):
    project_dir, outputs = _build
    produced = outputs.get(kind)
    if produced is None:
        pytest.skip(f'{project_dir.name} does not produce {kind}')

    expected_dir = project_dir / f'expected_{kind}'

    if regenerate:
        _bless(expected_dir, produced)
        return

    assert expected_dir.is_dir(), f'missing {expected_dir} (run pytest --regenerate to create it)'
    expected = {f.name: f.read_text(encoding='utf-8') for f in expected_dir.iterdir() if f.is_file()}

    missing = sorted(set(expected) - set(produced))
    unexpected = sorted(set(produced) - set(expected))
    assert not missing, f'{kind}: expected files not produced: {missing}'
    assert not unexpected, f'{kind}: unexpected files produced: {unexpected}'

    diffs = [
        _diff(name, expected[name], produced[name]) for name in sorted(expected) if expected[name] != produced[name]
    ]
    assert not diffs, '\n\n'.join(diffs)


def test_werror_fails_on_an_unresolved_reference(tmp_path):
    (tmp_path / 'src').mkdir()
    (tmp_path / 'src' / 'w.h').write_text('/// @file\n/// @brief See @ref not_a_symbol.\n#pragma once\n')
    (tmp_path / 'poxy.toml').write_text("name = 'Werror'\n\n[sources]\nrecursive_paths = './src'\n")
    args = (tmp_path, '--noassets', '--html', '--no-xml')
    assert run_poxy(*args).returncode == 0
    assert run_poxy(*args, '--werror', check=False).returncode == 1


def test_code_fences_with_language_names(tmp_path):
    (tmp_path / 'README.md').write_text(
        "# Fences\n\n```meson\nexecutable('a', 'b.c')\n```\n\n```plaintext\npip install a\n```\n"
    )
    (tmp_path / 'poxy.toml').write_text("name = 'Fences'\nmain_page = 'README.md'\n")
    run_poxy(tmp_path, '--noassets', '--html', '--no-xml', '--werror')
    page = bs4.BeautifulSoup((tmp_path / 'html' / 'index.html').read_text(encoding='utf-8'), 'html.parser')
    meson, plaintext = page.select('article pre')
    assert meson.span is not None and plaintext.span is None


def test_a_list_of_subpages_has_the_style_of_an_index_page(tmp_path):
    (tmp_path / 'pages.dox').write_text(
        '/** @page a A\n\n- @subpage b\n- @subpage c\n\nText.\n\n- @ref b\n- @ref d */\n'
        '/** @page b B\nB. */\n/** @page c C\nC. */\n/** @page d D\nD. */\n'
    )
    (tmp_path / 'poxy.toml').write_text("name = 'Subpages'\n[sources]\npaths = ['.']\npatterns = ['*.dox']\n")
    run_poxy(tmp_path, '--noassets', '--html', '--no-xml', '--werror')
    page = bs4.BeautifulSoup((tmp_path / 'html' / 'a.html').read_text(encoding='utf-8'), 'html.parser')
    lists = {ul.get_text(' '): ul.get('class') for ul in page.select('article ul')}
    assert lists == {'B C': ['m-doc'], 'B D': None}


def test_pages_bundle_iframe_content(tmp_path):
    """The 'pages' feature bundles each page's content into html/<id>/ next to the generated page. The
    snapshot only diffs top-level pages, so assert the copied tree on disk here (a real build's iframes
    resolve; the sanitized golden directory deliberately omits this raw content)."""
    work = tmp_path / 'work'
    shutil.copytree(TESTS_ROOT / 'test_pages', work, ignore=shutil.ignore_patterns('expected_*'))
    run_poxy(work, '--noassets', '--html', '--no-xml')
    html = work / 'html'
    assert (html / 'coverage.html').is_file()  # generated page
    assert (html / 'coverage' / 'index.html').is_file()  # bundled directory content
    assert (html / 'notes' / 'notes.html').is_file()  # bundled single file
    assert not (html / 'upstream').exists()  # url-based page bundles nothing


def test_blog_stages_media_per_post(tmp_path):
    """Doxygen resolves images by basename, so two posts each carrying a 'diagram.png' used to collide
    down to a single staged file with one of them silently missing. Assert both survive, distinctly."""
    work = tmp_path / 'work'
    shutil.copytree(TESTS_ROOT / 'test_blog', work, ignore=shutil.ignore_patterns('expected_*'))
    run_poxy(work, '--noassets', '--html', '--no-xml')
    html = work / 'html'
    first = html / 'blog' / '2026-03-02' / 'diagram.png'
    second = html / 'blog' / '2026-04-11' / 'diagram.png'
    assert first.is_file()
    assert second.is_file()
    assert first.read_bytes() != second.read_bytes()
    assert not (html / 'diagram.png').exists()  # nothing flattened into the output root


def test_pages_sharing_a_heading_do_not_collide(tmp_path):
    """Doxygen section labels are global, so two pages headed 'Overview' used to warn and then kill the
    build with an m.css id-prefix assertion. Anchors must be namespaced per page."""
    work = tmp_path / 'work'
    (work / 'src').mkdir(parents=True)
    (work / 'src' / 'w.h').write_text('#pragma once\n\n/// @brief A widget.\nstruct widget { int v; };\n')
    (work / 'poxy.toml').write_text(
        "name = 'Dup'\ncpp = 20\n\n[sources]\npaths = '.'\nrecursive_paths = './src'\nstrip_paths = '.'\n"
    )
    (work / 'a.md').write_text('# Page A {#page_a}\n\n## Overview\n\nText A.\n')
    (work / 'b.md').write_text('# Page B {#page_b}\n\n## Overview\n\nText B.\n')

    run_poxy(work, '--noassets', '--html', '--no-xml', '--werror')
    assert 'id="a_overview"' in (work / 'html' / 'page_a.html').read_text(encoding='utf-8')
    assert 'id="b_overview"' in (work / 'html' / 'page_b.html').read_text(encoding='utf-8')


def test_blog_posts_sharing_a_heading_do_not_collide(tmp_path):
    """The same collision between two blog posts, which reach doxygen as synthetic .dox pages."""
    work = tmp_path / 'work'
    (work / 'src').mkdir(parents=True)
    (work / 'blog').mkdir(parents=True)
    (work / 'src' / 'w.h').write_text('#pragma once\n\n/// @brief A widget.\nstruct widget { int v; };\n')
    (work / 'poxy.toml').write_text(
        "name = 'Dup'\ncpp = 20\n\n[sources]\nrecursive_paths = './src'\nstrip_paths = '.'\n"
    )
    for name, title in (('2026-01-01_alpha', 'Alpha'), ('2026-01-02_beta', 'Beta')):
        (work / 'blog' / f'{name}.md').write_text(f'# {title}\n\n## Introduction\n\nProse.\n')

    run_poxy(work, '--noassets', '--html', '--no-xml', '--werror')
    alpha = (work / 'html' / 'blog_2026_01_01_alpha.html').read_text(encoding='utf-8')
    beta = (work / 'html' / 'blog_2026_01_02_beta.html').read_text(encoding='utf-8')
    assert 'id="blog_2026_01_01_alpha_introduction"' in alpha
    assert 'id="blog_2026_01_02_beta_introduction"' in beta


def test_the_page_order_does_not_depend_on_the_temp_directory(tmp_path):
    work = tmp_path / 'm_work'
    (work / 'src').mkdir(parents=True)
    (work / 'src' / 'pages.dox').write_text('/** @page zebra Zebra\n\nZ.\n*/\n\n/** @page apple Apple\n\nA.\n*/\n')
    (work / 'CHANGELOG.md').write_text('# Changelog\n\nProse.\n')
    (work / 'poxy.toml').write_text(
        "name = 'Order'\nchangelog = 'CHANGELOG.md'\n\n[pages.upstream]\nurl = 'https://example.com'\n\n"
        "[sources]\nrecursive_paths = './src'\nstrip_paths = '.'\n"
    )

    outputs = []
    for temp_dir in ('a_temp', 'z_temp'):  # sorts before the sources, sorts after the sources
        run_poxy(work, '--noassets', '--html', '--no-xml', '--temp-dir', tmp_path / temp_dir)
        files = ('pages.html', 'searchdata-v2.js', 'Order.tagfile.xml')
        outputs.append({name: (work / 'html' / name).read_text(encoding='utf-8') for name in files})
    assert outputs[0] == outputs[1]

    page = bs4.BeautifulSoup(outputs[0]['pages.html'], 'html.parser')
    assert page.article is not None
    links = [a['href'] for a in page.article('a', class_='m-doc') if isinstance(a, bs4.Tag)]
    assert links == ['zebra.html', 'apple.html', 'poxy_changelog.html', 'upstream.html']


def test_blog_drafts_are_excluded_unless_requested(tmp_path):
    """A draft must emit no page at all, which a golden diff cannot assert."""
    work = tmp_path / 'work'
    shutil.copytree(TESTS_ROOT / 'test_blog', work, ignore=shutil.ignore_patterns('expected_*'))
    run_poxy(work, '--noassets', '--html', '--no-xml')
    draft = work / 'html' / 'blog_2026_05_30_a_draft.html'
    assert not draft.exists()
    assert 'A Draft' not in (work / 'html' / 'blog.html').read_text(encoding='utf-8')

    run_poxy(work, '--noassets', '--html', '--no-xml', '--drafts')
    assert draft.is_file()


@pytest.fixture(scope='module')
def _site(tmp_path_factory):
    """one build that covers the output a golden diff does not check"""
    work = tmp_path_factory.mktemp('site')
    (work / 'src').mkdir()
    (work / 'src' / 'w.h').write_text(
        '/// @file\n/// @brief x\n#pragma once\n\n/// @brief A widget with a [list].\nstruct widget { int v; };\n'
    )
    (work / 'blog').mkdir()
    (work / 'blog' / '2026-01-15_public.md').write_text(
        '# Public\n\nProse.\n\n## Links [h](/heading)\n\n'
        '[**a** `b`](/a_b "title") [c][ref] [d](.clang-format) [e](/) [f](//example.com/f)\n\n'
        '| table |\n|---|\n| [g](/table) |\n\n    [code](/code)\n\n[ref]: /ref\n'
    )
    (work / 'blog' / '2026-01-16_secret.md').write_text('+++\ndraft = true\n+++\n\n# Secret\n\nUnreleased.\n')
    (work / 'images').mkdir()
    (work / 'images' / 'banner.png').write_bytes(b'')
    (work / 'README.md').write_text(
        '[![Site](images/banner.png)](https://example.com/)\n[![CI](https://example.com/badge.svg)](https://ci.test)\n'
        '===\n\n[lists] [blog] by [@a-is](https://github.com/a-is)\n\n'
        '[lists]: https://example.com/lists.html\n[blog]: https://example.com/#blog\n\n'
        'Caf&#xE9;e &#8212; `&#8212;` [other](/other/index.html)\n\n@python\n# comment\n@endpython\n',
        encoding='utf-8',
    )
    (work / 'lists.md').write_text(
        '# Lists {#lists}\n\n@see\n\n-   widget\n-   widget::v\n\nBetween.\n\n@note\n\n1. one\n2. two\n\nAfter.\n'
    )
    (work / 'verify.html').write_text('google-site-verification: verify.html')
    (work / 'poxy.toml').write_text(
        "name = 'A/B'\n"
        "description = 'say \"hi\" to C:\\Users'\n"
        "site_url = 'https://example.com'\n"
        "extra_files = ['verify.html']\n"
        "main_page = 'README.md'\n"
        "[sources]\nrecursive_paths = ['.']\nstrip_paths = ['.']\n"
        "[redirects]\n'old.html' = 'lists.html'\n'index.html#old' = 'lists.html'\n"
    )
    run_poxy(work, '--noassets', '--html', '--no-xml')
    return work / 'html'


def test_the_banner_badges_and_links_of_a_readme(_site):
    page = bs4.BeautifulSoup((_site / 'index.html').read_text(encoding='utf-8'), 'html.parser')
    article = page.article
    assert article is not None and article.h1 is None
    banner = article.select_one('#poxy-main-banner')
    assert banner is not None and (banner['src'], banner['alt']) == ('banner.png', 'Site')
    assert (_site / 'banner.png').is_file()
    badges = article.select('#poxy-badges > span > a[href="https://ci.test"] > img')
    assert [badge['src'] for badge in badges] == ['https://example.com/badge.svg']
    links = {a.get_text(): a['href'] for a in article.select('p > a')}
    assert (links['lists'], links['blog']) == ('lists.html', '#blog')
    assert links['@a-is'] == 'https://github.com/a-is'


def test_redirects(_site):
    assert 'url=lists.html"' in (_site / 'old.html').read_text(encoding='utf-8')
    script = '<script>redirect_old_anchors({"old": "lists.html"});</script>'
    assert script in (_site / 'index.html').read_text(encoding='utf-8')
    assert script not in (_site / 'lists.html').read_text(encoding='utf-8')
    assert 'old.html' not in (_site / 'sitemap.xml').read_text(encoding='utf-8')


def test_the_feed_link_works_on_every_page(_site):
    assert (_site / 'feed.xml').is_file()
    pages = [f for f in _site.glob('*.html') if '<article>' in f.read_text(encoding='utf-8')]
    assert pages
    for page in pages:
        assert '<a href="feed.xml" type="application/rss+xml">Feed</a>' in page.read_text(encoding='utf-8'), page.name


def test_an_html_file_in_extra_files_is_copied_verbatim(_site):
    assert (_site / 'verify.html').read_text() == 'google-site-verification: verify.html'


def test_a_draft_in_a_recursive_source_path_is_not_built(_site):
    for page in _site.glob('*.html'):
        assert 'Unreleased' not in page.read_text(encoding='utf-8'), page.name


def test_the_description_meta_tag(_site):
    page = bs4.BeautifulSoup((_site / 'index.html').read_text(encoding='utf-8'), 'html.parser')
    tag = page.find('meta', attrs={'name': 'description'})
    assert isinstance(tag, bs4.Tag) and tag['content'] == 'say "hi" to C:\\Users'


def test_the_tagfile_of_a_project_with_a_slash_in_its_name(_site):
    assert (_site / 'A_B.tagfile.xml').is_file()


def test_main_page_markdown(_site):
    page = bs4.BeautifulSoup((_site / 'index.html').read_text(encoding='utf-8'), 'html.parser')
    article = page.article
    assert article is not None
    paragraph = article('p')[-1]
    assert isinstance(paragraph, bs4.Tag)
    assert paragraph.get_text() == 'Caf\xe9e \N{EM DASH} &#8212; other'
    assert paragraph.a is not None and paragraph.a['href'] == '/other/index.html'
    assert article.pre is not None and article.pre.get_text() == '# comment'


def test_links_relative_to_the_website_root(_site):
    page = bs4.BeautifulSoup((_site / 'blog_2026_01_15_public.html').read_text(encoding='utf-8'), 'html.parser')
    assert page.article is not None
    links = {' '.join(a.get_text().split()): a['href'] for a in page.article('a') if isinstance(a, bs4.Tag)}
    expected = {'a b': '/a_b', 'c': '/ref', 'd': '.clang-format', 'e': '/', 'f': '//example.com/f', 'g': '/table'}
    assert {text: links.get(text) for text in expected} == expected
    assert page.article.pre is not None and page.article.pre.get_text().strip() == '[code](/code)'
    for file in _site.rglob('*.html'):
        assert SENTINEL_LINK not in file.read_text(encoding='utf-8'), file.name


def test_a_list_after_a_bare_block_command_and_a_blank_line_is_in_the_block(_site):
    page = bs4.BeautifulSoup((_site / 'lists.html').read_text(encoding='utf-8'), 'html.parser')
    assert page.article is not None
    blocks = [block for block in page.article('aside') if isinstance(block, bs4.Tag)]
    assert [[item.get_text().strip() for item in block('li')] for block in blocks] == [
        ['widget', 'widget::v'],
        ['one', 'two'],
    ]
    assert [p.get_text() for p in page.article('p')] == ['Between.', 'After.']


def test_a_bracketed_word_in_a_comment_is_not_a_tag(_site):
    assert 'with a [list].' in (_site / 'structwidget.html').read_text(encoding='utf-8')


def _member_anchors(root, header: str) -> dict:
    """builds a header and returns {stable anchor: anchor from doxygen}."""
    (root / 'include' / 'sub').mkdir(parents=True)
    (root / 'include' / 'sub' / 'w.h').write_text(header, encoding='utf-8')
    config = "name = 'Anchors'\n\n[sources]\nrecursive_paths = 'include'\n"
    (root / 'poxy.toml').write_text(config, encoding='utf-8')

    run_poxy(root, '--noassets', '--html', '--no-xml', '--werror')
    assert (root / 'html' / 'dir_include_sub.html').is_file()
    page = bs4.BeautifulSoup((root / 'html' / 'structwidget.html').read_text(encoding='utf-8'), 'html.parser')
    ids = [tag['id'] for tag in page.select('[id]')]
    assert len(ids) == len(set(ids))
    links = {str(a['href']) for a in page.select('a[href^="#"]')}
    assert {'#search-2', '#push', '#push-2', '#operator-eq', '#mode-fast'} <= links
    return {str(old.parent['id']): old['id'] for old in page.select('.poxy-old-anchor') if old.parent}


def test_member_anchors_do_not_depend_on_the_declaration(tmp_path):
    header = '''/// @file
/// @brief x

/// @dir
/// @brief A directory.

#pragma once

/// @brief A widget. See widget::push(int) and widget::search().
struct widget {
    /// @brief The mode.
    enum class mode : int {
        fast, ///< Fast.
        slow ///< Slow.
    };
    /// @brief Pushes.
    void push(int value);
    /// @brief Pushes two.
    void push(int first, int second);
    /// @brief Searches.
    int search() const;
    /// @brief Compares.
    bool operator==(const widget& other) const;
};
'''
    edited = header
    for old, new in (
        ('mode : int', 'mode : unsigned'),
        ('int value', 'int v = 1'),
        ('int second', 'int s'),
        ('search() const', 'search() const noexcept'),
        ('bool operator==(const widget& other)', 'constexpr bool operator==(const widget& rhs)'),
    ):
        assert old in edited
        edited = edited.replace(old, new)
    before = _member_anchors(tmp_path / 'before', header)
    after = _member_anchors(tmp_path / 'after', edited)
    assert set(before) == {'mode', 'mode-fast', 'mode-slow', 'push', 'push-2', 'search-2', 'operator-eq'}
    assert set(after) == set(before)
    assert after != before


def test_the_default_include_is_relative_to_the_source_directory(tmp_path):
    (tmp_path / 'include' / 'lib').mkdir(parents=True)
    header = '/// @file\n/// @brief x\n#pragma once\n\n/// @brief A widget.\nstruct widget {};\n'
    (tmp_path / 'include' / 'lib' / 'w.h').write_text(header, encoding='utf-8')
    config = "name = 'Paths'\n\n[sources]\nrecursive_paths = 'include'\n"
    (tmp_path / 'poxy.toml').write_text(config, encoding='utf-8')

    run_poxy(tmp_path, '--noassets', '--html', '--no-xml', '--werror')
    page = bs4.BeautifulSoup((tmp_path / 'html' / 'structwidget.html').read_text(encoding='utf-8'), 'html.parser')
    include = page.find('div', class_='m-doc-include')
    assert isinstance(include, bs4.Tag)
    assert include.get_text().strip() == '#include <lib/w.h>'
