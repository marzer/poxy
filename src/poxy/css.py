#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Functions for working with CSS files.
"""

import math

from . import paths
from .utils import *

RX_COMMENT = re.compile(r'''/[*].*?[*]/''', flags=re.DOTALL)
RX_IMPORT = re.compile(r'''@import\s+url\(\s*['"]?\s*(.+?)\s*['"]?\s*\)\s*;''', flags=re.I)
RX_GOOGLE_FONT = re.compile(
    r'''url\(\s*['"]?(https://fonts[.]gstatic[.]com/[a-z0-9_/%+?:-]+?[.]woff2)['"]?\s*\)''', flags=re.I
)


def strip_comments(text) -> str:
    return RX_COMMENT.sub('', text)


def strip_quotes(text):
    if text.startswith(r'"') or text.startswith(r"'"):
        text = text[1:]
    if text.endswith(r'"') or text.endswith(r"'"):
        text = text[:-1]
    return text


def resolve_imports(text, cwd=None, use_cached_fonts=True) -> tuple[str, bool]:
    """Returns the text with the contents of the imported files, and true if one of them is a file of m.css."""
    if cwd is None:
        cwd = Path.cwd()
    cwd = coerce_path(cwd).resolve()
    assert_existing_directory(cwd)

    had_mcss_files = False

    def match_handler(m):
        nonlocal had_mcss_files

        import_path = strip_quotes(m[1].strip())
        path: typing.Optional[Path] = None
        path_ok = lambda: path is not None and path.exists() and path.is_file()

        # download + cache uris locally
        if is_uri(import_path):
            paths.GENERATED.mkdir(exist_ok=True)
            path = Path(paths.GENERATED, rf'{sha1(import_path.lower())}.css')
            if not path_ok() or (not use_cached_fonts and str(import_path).find(r'font') != -1):
                print(rf"Downloading {import_path}")
                data = download_text(import_path)
                write_text(path, data, logger=True)

        # otherwise just check cwd
        if not path_ok():
            path = Path(typing.cast(Path, cwd), import_path)

        # if we still haven't found a match just leave the @import statement as it was
        if not path_ok():
            return m[0]
        assert path is not None  # narrowing: path_ok() guarantees this

        text = strip_comments(read_all_text_from_file(path, logger=True)).strip()
        header = rf'/*==== {import_path} {"=" * (110 - len(import_path))}*/'
        text = f'\n\n{header}\n{text}\n\n'

        res = resolve_imports(text, cwd=path.parent, use_cached_fonts=use_cached_fonts)
        had_mcss_files = had_mcss_files or res[1] or paths.MCSS in path.resolve().parents
        return res[0]

    return (RX_IMPORT.sub(match_handler, text), had_mcss_files)


def resolve_google_fonts(text, use_cached_fonts=True) -> str:
    def match_handler(m):
        uri = strip_quotes(m[1].strip())
        file_name = uri[uri.rfind('/') + 1 :]
        paths.FONTS.mkdir(exist_ok=True)
        path = Path(paths.FONTS, rf'{file_name}')
        if not path.exists() or not use_cached_fonts:
            print(rf"Downloading {uri}")
            data = download_binary(uri)
            print(rf"Writing {path}")
            with open(path, 'wb') as f:
                f.write(data)

        return rf"url('fonts/{file_name}')"

    return RX_GOOGLE_FONT.sub(match_handler, text)


def minify(text) -> str:
    """One line for each rule. Comments stay."""
    verbatim = r'''("[^"]*"|'[^']*'|/\*.*?\*/)'''
    keep = lambda m: m[1] or m[2]
    text = re.sub(rf'{verbatim}|()\s+', lambda m: m[1] or ' ', text, flags=re.DOTALL)
    text = re.sub(rf'{verbatim}|\s*([{{}};,>])\s*', keep, text, flags=re.DOTALL)
    text = re.sub(rf'{verbatim}|;(}})', keep, text, flags=re.DOTALL)
    text = re.sub(r'\s*(/\*.*?\*/)\s*', r'\n\1\n', text, flags=re.DOTALL)
    return re.sub(rf'{verbatim}|}}(?=[^}}\n])', lambda m: m[1] or '}\n', text, flags=re.DOTALL).strip()


def regenerate_builtin_styles(use_cached_fonts=True):
    paths.GENERATED.mkdir(exist_ok=True)
    if not use_cached_fonts:
        delete_directory(paths.FONTS, logger=True)
    THEMES = (Path(paths.CSS, r'poxy.css'),)
    for theme_source_file in THEMES:
        text = strip_comments(read_all_text_from_file(theme_source_file, logger=True))
        text, had_mcss_files = resolve_imports(text, cwd=theme_source_file.parent, use_cached_fonts=use_cached_fonts)  #
        text = resolve_google_fonts(text, use_cached_fonts=use_cached_fonts)
        text = re.sub(r':(before|after)', r'::\1', text)
        text = re.sub(r':::+(before|after)', r'::\1', text)
        text = text.replace('\r\n', '\n')
        text = text.replace('\r', '\n')
        text = minify(text)
        if had_mcss_files:
            mcss_license = read_all_text_from_file(Path(paths.MCSS, 'COPYING'), logger=True).strip()
            text = rf'''/*
This file was automatically generated from multiple sources,
some of which included stylesheets from mosra/m.css.
The license for that project is as follows:

{mcss_license}
*/
{text}
'''
        theme_dest_file = Path(paths.GENERATED, theme_source_file.name)
        write_text(theme_dest_file, text, logger=True)


def hex_to_oklch(text: str) -> tuple[float, float, float]:
    """Converts #rgb or #rrggbb to (lightness 0..1, chroma, hue in degrees)."""
    digits = text.strip().lstrip(r'#')
    if len(digits) == 3:
        digits = ''.join(d * 2 for d in digits)
    if not re.fullmatch(r'[0-9a-fA-F]{6}', digits):
        raise ValueError(rf"expected a colour like '#5b9dd9', got {text!r}")

    # https://bottosson.github.io/posts/oklab/
    channels = [int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    lightness = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    green_red = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    blue_yellow = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return lightness, math.hypot(green_red, blue_yellow), math.degrees(math.atan2(blue_yellow, green_red)) % 360


__all__ = [
    'hex_to_oklch',
    'strip_comments',
    'strip_quotes',
    'resolve_imports',
    'resolve_google_fonts',
    'minify',
    'regenerate_builtin_styles',
]
