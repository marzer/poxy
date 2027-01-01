#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the use of a README as the main page (poxy.readme, poxy.pipeline.doxyfile).
"""

import pytest
from utils import make_context

from poxy.pipeline.doxyfile import preprocess_temp_pages
from poxy.readme import Image, read_header, sub_relative_links
from poxy.utils import Error

BANNER = Image('logo', 'a/banner.png', '')
CI = Image('ci', 'https://github.com/a/b/actions/workflows/ci.yaml/badge.svg', 'https://github.com/a/b/actions')
CI_TEXT = f'[![ci]({CI.src})]({CI.href})'


@pytest.mark.parametrize(
    'text,title,banner,badges',
    [
        ('# T\n\n![logo](a/banner.png)\n\ntext', 'T', BANNER, ()),
        ('# T\n![logo](a/banner.png)\n\ntext', 'T', BANNER, ()),
        ('# T {#t} #\n\n![logo](a/banner.png)\n\ntext', 'T {#t}', BANNER, ()),
        ('![logo](a/banner.png)\n\n# T\n\ntext', 'T', BANNER, ()),
        ('# ![logo](a/banner.png)\n\ntext', '', BANNER, ()),
        ('![logo](a/banner.png)\n\ntext', '', BANNER, ()),
        (f'# T\n\n![logo](a/banner.png)\n{CI_TEXT}\n\ntext', 'T', BANNER, (CI,)),
        (f'![logo](a/banner.png)\n{CI_TEXT}\n===\n\ntext', '', BANNER, (CI,)),
        (f'T\nU\n=\n\n{CI_TEXT} {CI_TEXT}\n\ntext', 'T U', None, (CI, CI)),
        (f'# T\n\n{CI_TEXT}\n\n![logo](a/banner.png)\n\ntext', 'T', None, (CI, BANNER)),
        ('# T\n\n![logo](<a/banner.png> "title")\n\ntext', 'T', BANNER, ()),
    ],
)
def test_read_header(text, title, banner, badges):
    assert read_header(text) == (title, banner, badges, 'text')


@pytest.mark.parametrize(
    'image', ['![logo][x]', '[![logo][X]][home]', '![x][]', '[![logo](a/banner.png)][home]', '[![logo][x]][missing]']
)
def test_the_images_in_a_header_can_use_link_definitions(image):
    definitions = '[x]: a/banner.png\n[home]: https://example.com\n'
    header = read_header(f'# T\n\n{image}\n\ntext\n\n{definitions}')
    assert header is not None and header.banner is not None
    assert header.banner.src == 'a/banner.png'
    assert header.banner.href == ('https://example.com' if 'home' in image else '')
    assert header.body == f'text\n\n{definitions}'


@pytest.mark.parametrize(
    'text',
    [
        '',
        '# T',
        '# T\n\ntext\n\n![logo](a/banner.png)',
        '# T\n\nsee ![logo](a/banner.png)',
        '# T\n\n## S\n\n![logo](a/banner.png)',
        '# T\n\n![logo][undefined]',
        '# T\n\n```\n![logo](a/banner.png)\n```',
    ],
)
def test_a_page_without_images_at_the_top_has_no_header(text):
    assert read_header(text) is None


@pytest.mark.parametrize(
    'text,expected',
    [
        ('[a](b.md)', '[a](<b.md|>)'),
        ('[a](./b/c.txt#d "title")', '[a](<./b/c.txt|#d> "title")'),
        ('[a]: ../b', '[a]: <../b|>'),
        ('[![a](b.png)](c)', '[![a](b.png)](<c|>)'),
        ('![a](b.png)', None),
        ('[a]: b.png', None),
        ('[a](#b)', None),
        ('[a](/b)', None),
        ('[a](//example.com/b)', None),
        ('[a](https://example.com/b)', None),
        ('[a](mailto:b@example.com)', None),
        ('`[a](b)`', None),
        ('```\n[a](b)\n```', None),
    ],
)
def test_sub_relative_links(text, expected):
    assert sub_relative_links(lambda path, suffix: f'<{path}|{suffix}>', text) == (expected or text)
    assert sub_relative_links(lambda path, suffix: None, text) == text


def process_readme(tmp_path, text: str, config=''):
    """the context, and the processed main page, of a repository with some files in it"""
    for file in ('.git/HEAD', 'LICENSE', 'docs/banner.png', 'docs/badge.svg', 'docs/guide.md', 'docs/a b.txt'):
        (tmp_path / file).parent.mkdir(exist_ok=True)
        (tmp_path / file).write_bytes(b'')
    (tmp_path / 'README.md').write_text(text, encoding='utf-8')
    config = f"name = 'p'\nmain_page = '../README.md'\n{config}\n[sources]\npaths = ['.']\n"
    context = make_context(tmp_path / 'docs', config)
    preprocess_temp_pages(context)
    assert context.main_page is not None
    return context, context.main_page.read_text(encoding='utf-8')


@pytest.mark.parametrize(
    'repo,pages', [("github = 'a/b'", 'https://github.com/a/b'), ("gitlab = 'a/b/c'", 'https://gitlab.com/a/b/c/-')]
)
def test_links_to_the_files_of_the_repository(tmp_path, repo, pages):
    text = '[a](LICENSE) [b](./LICENSE#L1) [c](docs/) [d](docs/a%20b.txt) [e](../x) [f](missing)'
    _, page = process_readme(tmp_path, text, repo)
    assert page == (
        f'[a]({pages}/blob/HEAD/LICENSE) [b]({pages}/blob/HEAD/LICENSE#L1) [c]({pages}/tree/HEAD/docs)'
        f' [d]({pages}/blob/HEAD/docs/a%20b.txt) [e](../x) [f](missing)'
    )


def test_a_link_to_a_page_of_the_documentation(tmp_path):
    _, page = process_readme(tmp_path, '[a](docs/guide.md) [b](docs/guide.md#c)', "github = 'a/b'")
    path = (tmp_path / 'docs' / 'guide.md').resolve().as_posix()
    assert page == f'[a]({path}) [b]({path})'


def test_relative_links_do_not_change_without_a_repository(tmp_path):
    assert process_readme(tmp_path, '[a](LICENSE)')[1] == '[a](LICENSE)'


def test_the_header_of_the_main_page(tmp_path):
    text = '[![a "b"](docs/banner.png)](https://example.com)\n[![MIT](docs/badge.svg)](LICENSE)\n===\n\n## S\n'
    context, page = process_readme(tmp_path, text, "github = 'a/b'\nlicense = 'MIT'")
    assert page == '# p\n\n@htmlonly<img class="m-image" src="banner.png" alt="a &quot;b&quot;" />@endhtmlonly\n\n## S'
    assert context.badges == (('MIT', 'badge.svg', 'https://github.com/a/b/blob/HEAD/LICENSE'),)
    assert context.has_main_page_badges
    for file in ('banner.png', 'badge.svg'):
        assert context.extra_files[file] == tmp_path / 'docs' / file


def test_a_banner_does_not_replace_the_badges_of_the_config(tmp_path):
    context, _ = process_readme(tmp_path, '# p\n\n![a](docs/banner.png)\n', "badges = { X = 'x.svg' }")
    assert ('X', 'x.svg', '') in context.badges
    assert not context.has_main_page_badges


def test_a_missing_image_at_the_top_of_the_main_page_is_left_for_doxygen(tmp_path):
    text = '# p\n\n![a](missing.png)'
    context, page = process_readme(tmp_path, text)
    assert page == text
    assert 'missing.png' not in context.extra_files


def test_an_image_with_the_name_of_another_file_is_an_error(tmp_path):
    (tmp_path / 'docs' / 'x').mkdir(parents=True)
    (tmp_path / 'docs' / 'x' / 'banner.png').write_bytes(b'')
    with pytest.raises(Error, match='^main_page: .+ has the same name as '):
        process_readme(tmp_path, '![a](docs/banner.png)', "extra_files = 'x/banner.png'")
