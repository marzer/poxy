#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Standalone markdown input filter, wired into Doxygen via FILTER_PATTERNS so it runs uniformly on every
markdown file Doxygen reads (not just the special main_page/changelog temp copies). Doxygen invokes it as
`<this> <file>` and reads the transformed content from stdout.

Kept dependency-free (stdlib only) and free of any `poxy` package import so it starts fast when spawned
once per file. The pure functions are unit-tested directly, and poxy.dox imports the heading helpers
from here rather than the other way around, so that constraint stays intact.
"""

import bisect
import collections
import itertools
import os
import re
import sys
import typing
import unicodedata
import zlib

SENTINEL_AMP = r'poxyentityamp'
SENTINEL_AT = r'poxyentityat'
SENTINEL_HEX = r'poxyentityhex'  # immediately followed by the entity's hex digits
SENTINEL_HEX_END = r'z'  # not a hex digit
SENTINEL_LINK = r'poxylinkstart'  # immediately followed by a link's destination

_ENTITY = re.compile(r'&(?:amp|#[xX](?P<hex>[0-9a-fA-F]{1,6})|#(?P<dec>[0-9]{1,7}));')
_HEX_SENTINEL = re.compile(rf'{SENTINEL_HEX}([0-9a-fA-F]{{1,6}}){SENTINEL_HEX_END}')

_TOC_BULLET = re.compile(r'^[ \t]*[-*+][ \t]+\[[^\]]+\]\(#[^)\s]*\)[ \t]*$')
_TOC_DIRECTIVE = re.compile(r'(?m)^[ \t]*(?:[@\\]tableofcontents\b|\[TOC\][ \t]*$)')

# doxygen omits the <tableofcontents> XML element for the HTML-generator-specific '@tableofcontents{HTML:N}'
# form and for markdown's '[TOC]', so m.css (which works from the XML) renders no TOC nav for those.
_TOC_HTML_LEVEL = re.compile(r'(?m)^([ \t]*)[@\\]tableofcontents\{[^}]*\bHTML:(\d+)[^}]*\}[ \t]*$')
_TOC_MARKDOWN = re.compile(r'(?m)^([ \t]*)\[TOC\][ \t]*$')

_LIST_MARKER = r'(?:[-*+]|[0-9]{1,9}[.)])[ \t]'
_LIST_ITEM = re.compile(rf'[ \t]*{_LIST_MARKER}')
_INDENTED_CODE = re.compile(r'(?: {4}| {0,3}\t)[ \t]*\S')
# a line with more backticks after the first ones is a code span
_FENCE = re.compile(rf'[ \t]*(?:{_LIST_MARKER}[ \t]*)*(`{{3,}}(?!.*`)|~{{3,}})')
_FENCE_END = re.compile(r'[ \t]*(`{3,}|~{3,})[ \t]*$')

# must match the @code aliases in defaults.py
_CODE_ALIASES = (r'cpp', r'out', r'python', r'meson', r'cmake', r'javascript', r'json', r'shell', r'bash')
_BLOCK_COMMAND = re.compile(r'[ \t]*[@\\](f[\[{]|[a-z]+\b)')
_BLOCK_COMMAND_ENDS = {r'startuml': r'[@\\]enduml\b', r'f[': r'[@\\]f\]', r'f{': r'[@\\]f\}'}
for _name in r'verbatim dot msc htmlonly latexonly xmlonly manonly rtfonly docbookonly'.split():
    _BLOCK_COMMAND_ENDS[_name] = rf'[@\\]end{_name}\b'
for _name in (r'code', *_CODE_ALIASES):
    _BLOCK_COMMAND_ENDS[_name] = rf'[@\\](?:endcode|e(?:nd)?(?:{"|".join(_CODE_ALIASES)}))\b'

# a code span can cross a line break, but not a blank line
_CODE_SPAN = re.compile(r'(?<![`\\])(`+)(?!`)(?:[^\n]|\n(?![ \t]*\n))+?(?<!`)\1(?!`)')
# at most 3 spaces of indent: 4+ is an indented code block, and doxygen renders it as one
_ATX = re.compile(r'^( {0,3})(#{1,6})([ \t].*)$')
_SETEXT = re.compile(r' {0,3}(=+|-+)[ \t]*$')
_RULE = re.compile(r' {0,3}-{3,}[ \t]*$')
_QUOTE_OR_TABLE_ROW = re.compile(r'[ \t]*(?:>|\|.*\|[ \t]*$)')
# a line that begins or ends a comment or a block element, or that is one tag
_HTML_BLOCK = re.compile(
    r' {0,3}(?:<!--|</?(?:blockquote|center|details|div|h[1-6]|hr|[ou]l|li|p|pre|summary|table|tbody|thead|t[dhr])\b'
    r'|</?[a-zA-Z][^<>]*>[ \t]*$)'
    r'|.*-->[ \t]*$'
)
_EXPLICIT_LABEL = re.compile(r'\{#([^}\s]+)\}[ \t]*$')
_MD_LINK = re.compile(r'\[([^\]]*)\]\([^)]*\)')
_IN_PAGE_LINK = re.compile(r'(?m)((?:(?<!\\)\]\(\s*|^ {0,3}\[[^\]\n]+\]:[ \t]*)<?#)([^\s)>]+)')
# skips images and links to markdown files, because doxygen looks for a file with that path
_ROOT_LINK = re.compile(
    r'(?m)(?P<image>!\[(?:[^\[\]\\]|\\.|\[[^\[\]]*\])*\]\()'
    r'|(?:(?<!\\)\]\(\s*<?|^ {0,3}\[[^\]\n]+\]:[ \t]*<?(?!\S+\.(?i:png|jpe?g|gif|svg|webp|avif|bmp|ico)\b))'
    r'(?=/|\.[^/#\s)>]*(?:[\s)>]|$))'
    r'(?!\S*\.(?i:md|markdown)(?:[\s)>]|$))'
)
LINK_DEFINITION = re.compile(r'(?m)^ {0,3}\[(?P<label>[^\]\n]+)\]:[ \t]*<?(?P<uri>[^\s>]+)')
_LINK_BEFORE_BRACKET = re.compile(r'(?<![\]\\!])\[(?P<label>[^\[\]]+)\](?=(?:[ \t]+|[ \t]*\n[ \t]*)[\[(])')
_PROFILE_LINK = re.compile(r'(?i)(?<=\[)@(?=(?P<user>[\w-]+)\]\(<?[^\s()<>]+/@?(?P=user)/?>?\))')
# deliberately excludes '_': it is not intra-word emphasis, and eating it would mangle the C++
# identifiers that turn up in headings constantly ('my_function' -> 'myfunction')
_MD_MARKUP = re.compile(r'[*`~]+')


def _delimited_block_end(lines, start: int) -> int:
    """Index of the line after the fenced or @code-style block at lines[start]. Returns start if no block begins there."""
    fence = _FENCE.match(lines[start])
    if fence:
        for i in range(start + 1, len(lines)):
            m = _FENCE_END.match(lines[i])
            if m and m[1].startswith(fence[1]):
                return i + 1
        return len(lines)

    command = _BLOCK_COMMAND.match(lines[start])
    end = _BLOCK_COMMAND_ENDS.get(command[1]) if command else None
    if end:
        for i in range(start, len(lines)):
            m = re.search(end, lines[i])
            if m:
                has_text_after_block = i == start and lines[i][m.end() :].strip()
                return start if has_text_after_block else i + 1
    return start


def _indented_block_end(lines, start: int) -> int:
    """Index of the line after the indented code block at lines[start]. Returns start if no block begins there."""
    end = start
    for i in range(start, len(lines)):
        if _INDENTED_CODE.match(lines[i]):
            end = i + 1
        elif lines[i].strip():
            break
    return end


def fence_mask(lines) -> list:
    """Per-line flags marking which lines are inside (or delimiting) a code block, or a block command like @dot."""
    mask = []
    in_list = False
    while len(mask) < len(lines):
        start = len(mask)
        after_blank = start == 0 or not lines[start - 1].strip()
        if _LIST_ITEM.match(lines[start]):
            in_list = True
        elif after_blank and lines[start][:1].strip():
            in_list = False

        end = _delimited_block_end(lines, start)
        # in a list, text with this indent can be a paragraph of an item
        if end == start and after_blank and not in_list:
            end = _indented_block_end(lines, start)
        mask += [True] * (end - start) if end > start else [False]
    return mask


def code_ranges(text: str) -> list:
    """The (start, end, is_block) offsets of every code block and code span, in order."""
    lines = text.split('\n')
    ranges = []
    start = 0
    for is_code, run in itertools.groupby(zip(fence_mask(lines), lines), key=lambda item: item[0]):
        end = start + sum(len(line) + 1 for _, line in run)
        if is_code:
            ranges.append((start, end, True))
        else:
            ranges += [(*m.span(), False) for m in _CODE_SPAN.finditer(text, start, end)]
        start = end
    return ranges


def sub_outside_code(pattern, repl: typing.Union[str, typing.Callable[[re.Match], str]], text: str) -> str:
    """re.sub() that ignores matches beginning in a code block or code span."""
    ranges = code_ranges(text)
    starts = [r[0] for r in ranges]

    def sub(m) -> str:
        i = bisect.bisect_right(starts, m.start()) - 1
        if i >= 0 and m.start() < ranges[i][1]:
            return m[0]
        return repl(m) if callable(repl) else m.expand(repl)

    return re.sub(pattern, sub, text)


# latin letters NFKD does not decompose, so they would otherwise degrade to a separator
_TRANSLITERATIONS = str.maketrans(
    {
        'ß': r'ss',
        'æ': r'ae',
        'Æ': r'ae',
        'œ': r'oe',
        'Œ': r'oe',
        'ø': r'o',
        'Ø': r'o',
        'đ': r'd',
        'Đ': r'd',
        'ð': r'd',
        'Ð': r'd',
        'ł': r'l',
        'Ł': r'l',
        'þ': r'th',
        'Þ': r'th',
    }
)


# without this 'c++' slugs to 'c', silently merging with a 'c' tag or heading
_LANGUAGE_NAMES = re.compile(r'(?i)\b(c|g)\+\+')


def slugify(text: str) -> str:
    """Reduces text to a bare [a-z0-9_] slug, used for both heading anchors and post ids.

    NFKD-folds first so accented latin degrades to its base letter ('grusse' rather than 'gr_e').
    Returns '' when nothing survives, which callers handle: a wholly non-latin title is legitimate.
    """
    text = _MD_LINK.sub(r'\1', text)
    text = re.sub(r'\{#[^}]*\}', '', text)
    text = _MD_MARKUP.sub('', text)
    text = _LANGUAGE_NAMES.sub(r'\1pp', text)
    text = text.translate(_TRANSLITERATIONS)
    text = unicodedata.normalize(r'NFKD', text)
    text = ''.join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r'[^a-zA-Z0-9]+', r'_', text.strip().lower())
    return text.strip(r'_')


def split_heading_label(heading: str) -> tuple:
    """Splits a heading's trailing '{#label}' off it, returning (text, label). label is '' if it had none."""
    m = _EXPLICIT_LABEL.search(heading)
    if not m:
        return (heading.strip(), '')
    return (heading[: m.start()].strip(), m[1])


def _can_be_underlined(lines, i: int) -> bool:
    """False if lines[i] belongs to a list, a quote, a table or a block of html, where '---' is a horizontal rule."""
    first = i
    while first > 0:
        above = lines[first - 1]
        if not above.strip() or _ATX.match(above) or _SETEXT.match(above) or _FENCE_END.match(above):
            break
        first -= 1
    # '1. Introduction' on its own is the text of a heading in many documents
    is_list = _LIST_ITEM.match(lines[first]) and (first < i or not lines[first].lstrip()[0].isdigit())
    is_quote_or_table = _QUOTE_OR_TABLE_ROW.match(lines[first]) or _QUOTE_OR_TABLE_ROW.match(lines[i])
    return not (is_list or is_quote_or_table or _HTML_BLOCK.match(lines[i]) or _INDENTED_CODE.match(lines[first]))


def setext_to_atx(text: str) -> str:
    """Rewrites '===' / '---' underlined headings into their equivalent '#' / '##' form."""
    lines = text.split('\n')
    mask = fence_mask(lines)
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        out.append(line)
        if i == len(lines) or mask[i - 1] or mask[i] or not line.strip() or line.lstrip().startswith(r'#'):
            continue
        underline = _SETEXT.match(lines[i])
        if not underline:
            continue
        if _RULE.match(lines[i]) and not _can_be_underlined(lines, i - 1):
            out.append('')  # after a blank line, doxygen does not take the rule for an underline
        else:
            out[-1] = rf'{"#" if underline[1][0] == "=" else "##"} {line.strip()}'
            i += 1
    return '\n'.join(out)


def promote_headings(text: str) -> str:
    """Shifts every heading up so the shallowest becomes '#', preserving the relative nesting.

    Headings inside a '@page' .dox must start at '#'; a leading '##' makes doxygen emit
    "found subsection command outside of section context", which --werror turns into a build failure.
    """
    lines = text.split('\n')
    mask = fence_mask(lines)
    headings = []
    for i, line in enumerate(lines):
        m = None if mask[i] else _ATX.match(line)
        if m:
            headings.append((i, m))
    if not headings:
        return text

    shift = min(len(m[2]) for _, m in headings) - 1
    if shift <= 0:
        return text
    for i, m in headings:
        lines[i] = rf'{m[1]}{m[2][shift:]}{m[3]}'
    return '\n'.join(lines)


def label_headings(text: str, prefix: str = '', *, skip_title: bool = False) -> str:
    """Gives every unlabelled heading an explicit '{#<prefix>_<slug>}' derived from its text.

    Doxygen's fallback 'autotoc_md<N>' anchors come from a counter that is global to the whole run and
    keyed off input processing order, so adding a page silently renumbers the heading anchors of every
    other page in the site. That breaks deep links into them and makes markdown output non-convergent.

    The prefix is not decoration: doxygen section labels share one global namespace, so two pages both
    headed 'Overview' produce "multiple use of section label" and then crash m.css with an id-prefix
    assertion. Callers pass something unique to the page. Already-labelled headings are left alone, so
    this is idempotent.
    """
    lines = text.split('\n')
    mask = fence_mask(lines)
    prefix = slugify(prefix)

    # doxygen takes the opening heading's label as the whole page's id, so labelling it renames the
    # output file. it is the page title rather than a section, so it needs no anchor of its own.
    title_line = -1
    if skip_title:
        for i, line in enumerate(lines):
            if mask[i] or not line.strip():
                continue
            title_line = i if _ATX.match(line) else -1
            break

    used = set()
    for i, line in enumerate(lines):
        if mask[i] or not _ATX.match(line):
            continue
        m = _EXPLICIT_LABEL.search(line)
        if m:
            used.add(m[1])

    for i, line in enumerate(lines):
        if mask[i] or i == title_line:
            continue
        m = _ATX.match(line)
        if not m or _EXPLICIT_LABEL.search(line):
            continue
        base = slugify(m[3]) or r'section'
        base = rf'{prefix}_{base}' if prefix else base
        slug = base
        n = 2
        while slug in used:
            slug = rf'{base}_{n}'
            n += 1
        used.add(slug)
        lines[i] = rf'{line.rstrip()} {{#{slug}}}'
    return '\n'.join(lines)


def _github_anchor(heading: str) -> str:
    text = re.sub(r'[ \t]+#+[ \t]*$', '', _MD_LINK.sub(r'\1', heading))
    text = re.sub(r'&#?\w+;|[^\w\- ]', '', text.strip().lower())
    return text.replace(r' ', r'-')


def resolve_heading_links(text: str) -> str:
    """Changes the in-page links that use the heading anchors of GitHub to the labels of those headings."""
    lines = text.split('\n')
    labels = {}
    counts = collections.Counter()
    for line, is_code in zip(lines, fence_mask(lines)):
        m = None if is_code else _ATX.match(line)
        if not m:
            continue
        heading, label = split_heading_label(m[3])
        anchor = _github_anchor(heading)
        count = counts[anchor]
        counts[anchor] += 1
        if label:
            labels.setdefault(rf'{anchor}-{count}' if count else anchor, label)

    def resolve(m) -> str:
        if m[2] in labels.values():
            return m[0]
        return m[1] + labels.get(m[2].lower(), m[2])

    return sub_outside_code(_IN_PAGE_LINK, resolve, text)


def normalize_toc_directives(text: str) -> str:
    """Retarget TOC directives doxygen would drop from XML so it emits <tableofcontents> (which m.css needs):
    '@tableofcontents{HTML:N}' -> '@tableofcontents{XML:N}' (doxygen then emits it, pruned to N levels), and
    markdown '[TOC]' -> '@tableofcontents' (full depth)."""
    text = sub_outside_code(_TOC_HTML_LEVEL, r'\1@tableofcontents{XML:\2}', text)
    text = sub_outside_code(_TOC_MARKDOWN, r'\1@tableofcontents', text)
    return text


def strip_handrolled_toc(text: str, *, has_title: bool = True, has_toc: bool = False) -> str:
    """Remove a hand-authored bullet-list table of contents - a contiguous run of list items that are each
    nothing but an in-page anchor link - and, if the document then has no TOC directive, insert an
    @tableofcontents where the list was so poxy still renders its styled TOC nav.

    Such lists are common in GitHub READMEs (auto-generated by various editors) but duplicate the TOC poxy
    builds from @tableofcontents. A list further down is a normal list, unless its heading says otherwise."""
    lines = text.split('\n')
    mask = fence_mask(lines)

    # find the first run of >= 2 consecutive TOC-bullet lines that is at the top or below a 'contents' heading
    can_be_toc = True
    headings_above = 0
    start = 0
    while start < len(lines):
        m = None if mask[start] else _ATX.match(lines[start])
        if m:
            headings_above += 1
            can_be_toc = headings_above <= int(has_title) or slugify(m[3]) in (r'contents', r'table_of_contents')
        end = start
        while end < len(lines) and not mask[end] and _TOC_BULLET.match(lines[end]):
            end += 1
        if can_be_toc and end - start >= 2:
            break
        start = max(end, start + 1)
    else:
        return text

    before, after = lines[:start], lines[end:]
    has_directive = any(_TOC_DIRECTIVE.match(line) for line, is_code in zip(lines, mask) if not is_code)
    if not has_toc and not has_directive:
        before.append(r'@tableofcontents')
    elif before and not before[-1].strip():
        while after and not after[0].strip():
            after.pop(0)
    return '\n'.join(before + after)


def protect_entities(text: str) -> str:
    """Hide HTML entities behind sentinels so doxygen does not mangle them (it otherwise turns a numeric
    character reference like &#x2764; into the literal text &amp;#x2764;). restore_entities() is the inverse.

    Entities in code are literal text. Doxygen can decode the ones in a code span, so their '&' is hidden."""

    def hide(m) -> str:
        if m[r'hex'] is None and m[r'dec'] is None:
            return SENTINEL_AMP
        digits = m[r'hex'] or rf'{int(m[r"dec"]):x}'
        return rf'{SENTINEL_HEX}{digits}{SENTINEL_HEX_END}'

    text = sub_outside_code(_ENTITY, hide, text)
    out = ''
    pos = 0
    for start, end, is_block in code_ranges(text):
        if not is_block:
            out += text[pos:start] + re.sub(r'&(?=#?\w+;)', SENTINEL_AMP, text[start:end])
            pos = end
    return out + text[pos:]


def restore_entities(text: str) -> str:
    """Replace the sentinels with the characters they stand for. The result is not HTML-escaped."""
    import html  # slow, and the filter does not need it

    # protect_links() does not recognise indented code in a list
    text = text.replace(SENTINEL_AMP, r'&').replace(SENTINEL_AT, r'@').replace(SENTINEL_LINK, r'')
    return _HEX_SENTINEL.sub(lambda m: html.unescape(rf'&#x{m[1]};'), text)


def protect_links(text: str) -> str:
    """Put a sentinel before each link destination that is a '/path' or a '.name'. Doxygen 1.18.0 reads those
    as a @ref and drops the link. fixups.restore_links() is the inverse."""
    return sub_outside_code(_ROOT_LINK, lambda m: m[0] if m[r'image'] else m[0] + SENTINEL_LINK, text)


def normalize_link_label(label: str) -> str:
    return ' '.join(label.split()).lower()


def split_adjacent_links(text: str) -> str:
    """Changes '[a] [b]' and '[a] (b)' to '[a][a] [b]' and '[a][a] (b)' if there is a definition of [a]. Doxygen
    ignores the space, and reads the brackets as the destination of the link."""
    labels = {normalize_link_label(m[r'label']) for m in LINK_DEFINITION.finditer(text)}
    if not labels:
        return text

    def split(m) -> str:
        return rf'{m[0]}[{m[r"label"]}]' if normalize_link_label(m[r'label']) in labels else m[0]

    return sub_outside_code(_LINK_BEFORE_BRACKET, split, text)


def protect_profile_links(text: str) -> str:
    """Hides the '@' of a link like '[@user](https://github.com/user)', because doxygen reads it as a command."""
    return sub_outside_code(_PROFILE_LINK, SENTINEL_AT, text)


def preprocess(text: str, prefix: str = '', *, has_title: bool = True, has_toc: bool = False) -> str:
    """Applies all of the markdown passes.

    has_title means that the opening heading is the title of the page. has_toc means that the page gets a
    table of contents from elsewhere."""
    # labelling runs before the sentinels go in, so slugs come from the real heading text
    text = label_headings(setext_to_atx(text), prefix, skip_title=has_title)
    text = protect_profile_links(split_adjacent_links(resolve_heading_links(text)))
    text = protect_links(protect_entities(text))
    if not has_toc:
        text = normalize_toc_directives(text)
    return strip_handrolled_toc(text, has_title=has_title, has_toc=has_toc)


def label_prefix(path: str, ambiguous_stems: typing.Collection[str] = ()) -> str:
    """The prefix for the heading labels of a file. This is the slug of the stem. If the stem is ambiguous, it is
    the slug of the path relative to the working directory. Both stay the same wherever the build runs."""
    stem = slugify(os.path.splitext(os.path.basename(path))[0])
    if stem and stem not in ambiguous_stems:
        return stem
    path = os.path.splitext(os.path.relpath(path))[0].replace('\\', r'/')
    slug = slugify(path.replace(r'../', r'parent/'))
    # paths that differ only in non-latin letters have the same slug
    return slug if path.isascii() else rf'{slug}_{zlib.crc32(os.fsencode(path)):08x}'


def read_markdown(path) -> tuple:
    """Returns (text, is_utf8). Bytes that are not utf-8 are replaced."""
    try:
        with open(path, encoding=r'utf-8-sig') as f:
            return (f.read(), True)
    except UnicodeDecodeError:
        with open(path, encoding=r'utf-8-sig', errors=r'replace') as f:
            return (f.read(), False)


def main() -> int:
    if len(sys.argv) < 2:
        return 1
    *ambiguous_stems, path = sys.argv[1:]
    text, is_utf8 = read_markdown(path)
    if not is_utf8:
        print(rf'{path}:1: warning: the file is not valid utf-8', file=sys.stderr)
    # sys.stdout uses the locale's encoding, and doxygen expects utf-8
    sys.stdout.buffer.write(preprocess(text, label_prefix(path, ambiguous_stems)).encode(r'utf-8'))
    return 0


if __name__ == r'__main__':
    sys.exit(main())
