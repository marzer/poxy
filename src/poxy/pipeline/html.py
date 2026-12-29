#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
m.css configuration + HTML post-processing stage. Generates the m.css conf.py and runs the
parallel HTML fixers over m.css's output.
"""

import concurrent.futures as futures
import html
import math
from io import StringIO

from .. import fixers, paths, soup
from ..project import Context
from ..svg import SVG
from ..utils import *
from ..version import *
from . import navigation

# the browser fetches the page behind a link when the pointer rests on it
_PREFETCH_RULES = r'{"prefetch": [{"where": {"href_matches": "./*.html"}, "eagerness": "moderate"}]}'

_SEARCH_HELP = '''<p class="m-noindent">Search for symbols, files, pages and modules. Prefixes are optional:
<code>bar</code> finds <code>foo::bar</code>. End with <code>:</code> or <code>/</code> to list the members of a symbol
or directory.</p>
<p class="m-noindent"><kbd>&uarr;</kbd> <kbd>&darr;</kbd> select, <kbd>Enter</kbd> open, <kbd>Tab</kbd> complete</p>
'''


_COMMUNITY_SITES = (
    (r'discord', r'Discord', (r'discord.com', r'discord.gg')),
    (r'matrix', r'Matrix', (r'element.io', r'matrix.to')),
    (r'slack', r'Slack', (r'slack.com',)),
)


def identify_community(uri: str) -> tuple[str, str]:
    """Returns the name of the icon, and the title of the link."""
    match = re.match(r'\w+://(?:www\.)?([^/?#]+)', uri)
    host = match[1].lower() if match else uri
    for name, title, domains in _COMMUNITY_SITES:
        if any(rf'.{host}'.endswith(rf'.{domain}') for domain in domains):
            return (name, title)
    return (r'community', host)


def preprocess_mcss_config(context: Context):
    assert context is not None
    assert isinstance(context, Context)

    # build HTML_HEADER
    html_header = ''
    if 1:
        # stylesheets
        for stylesheet in context.stylesheets:
            assert stylesheet is not None
            href = html.escape(str(stylesheet), quote=True)
            html_header += f'<link href="{href}" rel="stylesheet" referrerpolicy="no-referrer" />\n'
        # scripts
        for script in context.scripts:
            assert script is not None
            html_header += f'<script src="{html.escape(str(script), quote=True)}"></script>\n'
        for script in context.deferred_scripts:
            html_header += f'<script defer src="{html.escape(script, quote=True)}"></script>\n'
        if context.theme != r'custom':
            assert context.theme is not None
            if context.sidebar:
                html_header += '<script src="poxy/navigation.js"></script>\n'
            html_header += context.accent_style
            html_header += f'<script>initialize_theme("{context.theme}");</script>\n'
            html_header += f'<script type="speculationrules">{_PREFETCH_RULES}</script>\n'

        # metadata
        def add_tag(key_name, key, content):
            nonlocal html_header
            key = html.escape(str(key), quote=True)
            content = html.escape(str(content), quote=True)
            html_header += f'<meta {key_name}="{key}" content="{content}">\n'

        def add_meta(key, content):
            add_tag(r'property' if key.startswith((r'og:', r'article:')) else r'name', key, content)

        def add_default(key, content):
            if key not in context.meta_tags:
                add_meta(key, content)

        # metadata - project name
        if context.name:
            add_default(r'twitter:title', context.name)
            add_default(r'og:title', context.name)
            add_tag(r'itemprop', r'name', context.name)
        # metadata - project author
        if context.author:
            add_default(r'author', context.author)
            add_default(r'article:author', context.author)
        # metadata - project description
        if context.description:
            add_default(r'description', context.description)
            add_default(r'twitter:description', context.description)
            add_default(r'og:description', context.description)
            add_tag(r'itemprop', r'description', context.description)
        # metadata - robots
        if not context.robots:
            add_default(r'robots', r'noindex, nofollow')
            add_default(r'googlebot', r'noindex, nofollow')
        # metadata - misc
        add_default(r'format-detection', r'telephone=no')
        add_default(r'generator', rf'Poxy v{VERSION_STRING}')
        add_default(r'referrer', r'strict-origin-when-cross-origin')
        # metadata - additional user-specified tags
        for name, content in context.meta_tags.items():
            add_meta(name, content)
        # feed autodiscovery
        if context.has_feed:
            title = html.escape(rf'{context.name} blog' if context.name else r'Blog', quote=True)
            html_header += f'<link rel="alternate" type="application/rss+xml" title="{title}" href="feed.xml">\n'
        # html_header
        if context.html_header:
            html_header += f'{context.html_header}\n'
        html_header = html_header.rstrip()

    # build + write conf.py
    with StringIO(newline='\n') as conf_py:
        conf = lambda s='', end='\n': print(s, file=conf_py, end=end)

        # basic properties
        conf(rf"DOXYFILE = {str(context.doxyfile_path)!r}")
        conf(r"STYLESHEETS = []")  # suppress the default behaviour
        conf(rf'HTML_HEADER = {html_header!r}')
        conf(rf'SEARCH_HELP = {_SEARCH_HELP!r}')
        if context.theme in (r'auto', r'dark'):
            conf(r"THEME_COLOR = '#2f363e'")
        elif context.theme == r'light':
            conf(r"THEME_COLOR = '#eaedf1'")
        if context.favicon:
            conf(rf"FAVICON = {str(context.favicon)!r}")
        elif context.theme in (r'auto', r'dark'):
            conf(rf"FAVICON = 'favicon-dark.png'")
        elif context.theme == r'light':
            conf(rf"FAVICON = 'favicon-light.png'")
        conf(rf'SHOW_UNDOCUMENTED = {context.sources.extract_all}')
        conf(r'CLASS_INDEX_EXPAND_LEVELS = 3')
        conf(r'FILE_INDEX_EXPAND_LEVELS = 3')
        conf(r'CLASS_INDEX_EXPAND_INNER = True')
        conf(r'SEARCH_DOWNLOAD_BINARY = False')
        conf(r'SEARCH_DISABLED = False')

        # navbar
        NAVBAR_ALIASES = {
            # poxy -> doxygen
            r'classes': r'annotated',
            r'groups': r'modules',
        }
        NAVBAR_TO_KIND = {
            r'annotated': (r'class', r'struct', r'union'),
            r'concepts': (r'concept',),
            r'namespaces': (r'namespace',),
            r'pages': (r'page',),
            r'modules': (r'group',),
            r'files': (r'file', r'dir'),
        }
        navbar = ([], [])
        if context.navbar:
            # populate the navbar
            bar = [(NAVBAR_ALIASES[b] if b in NAVBAR_ALIASES else b) for b in context.navbar]
            # remove links to index pages that will have no entries
            for i in range(len(bar)):
                # macros are doxygen members, not compounds, so they aren't in compound_kinds
                if bar[i] == r'macros':
                    if not context.has_macros:
                        bar[i] = None
                    continue
                if bar[i] not in NAVBAR_TO_KIND:
                    continue
                found = False
                for kind in NAVBAR_TO_KIND[bar[i]]:
                    if kind in context.compound_kinds:
                        found = True
                        break
                if not found:
                    bar[i] = None
            bar = [b for b in bar if b is not None]
            bar = [link for b in bar for link in (context.community_uris if b == r'community' else (b,))]

            def icon_link(classes: str, icon: str, title: str, uri: str, id: str = r''):
                id = id or classes.partition(r' ')[0]
                svg = SVG(Path(paths.IMG, icon), logger=context.verbose_logger, root_id=rf'poxy-icon-{id}')
                title = html.escape(title, quote=True)
                uri = html.escape(uri, quote=True)
                return (rf'<a title="{title}" target="_blank" href="{uri}" class="poxy-icon {classes}">{svg}</a>', [])

            # handle theme, repo, community, sponsor, twitter, version
            for i in range(len(bar)):
                bar[i] = bar[i].strip()
                if bar[i] == r'repo':
                    repo = context.repo
                    if repo and Path(paths.IMG, repo.icon_filename).exists():
                        title = rf'View on {type(repo).__name__}'
                        bar[i] = icon_link(rf'repo {repo.KEY}', repo.icon_filename, title, repo.uri)
                    else:
                        bar[i] = None
                elif bar[i] == r'theme':
                    svg = SVG(
                        Path(paths.IMG, r'poxy-icon-theme.svg'),
                        logger=context.verbose_logger,
                        root_id=r'poxy-theme-switch-img',
                    )
                    bar[i] = (
                        r'<a title="Toggle dark and light themes" '
                        + r'id="poxy-theme-switch" href="javascript:void(null);" role="button" '
                        + rf'class="poxy-icon theme" onClick="toggle_theme(); return false;">{svg}</a>',
                        [],
                    )
                elif bar[i] == r'twitter':
                    uri = rf'https://twitter.com/{context.twitter}'
                    bar[i] = icon_link(r'twitter', r'poxy-icon-twitter.svg', r'Twitter', uri)
                elif bar[i] in context.community_uris:
                    name, title = identify_community(bar[i])
                    id = rf'community-{context.community_uris.index(bar[i]) + 1}'
                    bar[i] = icon_link(name, rf'poxy-icon-{name}.svg', title, bar[i], id=id)
                elif bar[i] == r'sponsor':
                    uri = context.sponsorship_uri
                    bar[i] = icon_link(r'sponsor', r'poxy-icon-sponsor.svg', r'Become a sponsor', uri)
                elif bar[i] == r'version':
                    bar[i] = (rf'<span class="poxy-navbar-version-selector">FIXME</span>', [])
                elif bar[i] in context.compounds:
                    compound = context.compounds[bar[i]]
                    bar[i] = (rf'<a href="{compound["filename"]}">{html.escape(compound["title"])}</a>', [])
                elif re.search(r'^\s*<\s*[aA]\s+', bar[i]):
                    bar[i] = (bar[i], [])
                elif re.search(r'[.]html?\s*$', bar[i], flags=re.I) and not is_uri(bar[i]):
                    if bar[i] in context.compound_pages:
                        title = html.escape(context.compound_pages[bar[i]][r'title'])
                        bar[i] = (rf'<a href="{bar[i]}">{title}</a>', [])
                    else:
                        bar[i] = (rf'<a href="{bar[i]}">{bar[i]}</a>', [])
                elif bar[i] != r'macros' and bar[i] not in NAVBAR_TO_KIND:
                    raise Error(rf"navbar: '{bar[i]}' is not an index page, or the id of a page or symbol")
            bar = [b for b in bar if b is not None]
            # automatically overflow onto the second row
            split = min(max(int(len(bar) / 2) + len(bar) % 2, 2), len(bar))
            for b, i in ((bar[:split], 0), (bar[split:], 1)):
                for j in range(len(b)):
                    if isinstance(b[j], tuple):
                        navbar[i].append(b[j])
                    else:
                        navbar[i].append((None, b[j], []))
        for i in (0, 1):
            if navbar[i]:
                conf(f'LINKS_NAVBAR{i + 1} = [\n\t', end='')
                conf(',\n\t'.join([rf'{b}' for b in navbar[i]]))
                conf(r']')
            else:
                conf(rf'LINKS_NAVBAR{i + 1} = []')

        # footer
        footer = []

        def add_link(href, text: str, attrs: str = r'target="_blank"'):
            bullet = r'&bull; ' if footer else ''
            footer.append(rf'{bullet}<a href="{html.escape(str(href), quote=True)}" {attrs}>{text}</a>')

        if context.repo:
            add_link(context.repo.uri, type(context.repo).__name__)
            add_link(context.repo.issues_uri, r'Report an issue')
        if context.sponsorship_uri:
            add_link(context.sponsorship_uri, r'Become a sponsor', r'class="sponsor" target="_blank"')
        if context.changelog:
            add_link(r'poxy_changelog.html', r'Changelog', '')
        if context.has_feed:
            add_link(r'feed.xml', r'Feed', r'type="application/rss+xml"')
        if context.license and context.license[r'uri']:
            add_link(context.license[r'uri'], r'License')
        if context.generate_tagfile:
            add_link(context.tagfile_path.name, r'Doxygen tagfile', r'target="_blank" type="text/xml" download')
        if footer:
            footer.append(r'<br><br>')
        footer.append(r'Site generated using <a href="https://github.com/marzer/poxy/">Poxy</a>')
        fine_print = '\n'.join(['', *footer, ''])
        conf(rf'FINE_PRINT = {fine_print!r}')

        conf_py_text = conf_py.getvalue()
        context.verbose(r'm.css conf.py:')
        context.verbose(conf_py_text, indent=r'   ')

        # write conf.py
        write_text(context.mcss_conf_path, conf_py_text, logger=context.verbose_logger)


# below this a worker process takes longer to start than it saves
_HTML_BYTES_PER_WORKER = 512 * 1024

_worker_context = None


def _initialize_worker(context):
    global _worker_context
    _worker_context = context


def _run_fixers(context: Context, path: Path, text: str) -> str:
    doc = None
    for fix in context.fixers:
        if isinstance(fix, fixers.HTMLFixer):
            if doc is None:
                doc = soup.HTMLDocument(text)
            fix(context, doc, path)
        else:
            if doc is not None:
                text = str(doc)
                doc = None
            text = fix(context, text, path)
    return text if doc is None else str(doc)


def postprocess_html_file(
    path: Path, run_fixers: bool, context: typing.Optional[Context] = None
) -> typing.Optional[navigation.PageData]:
    assert path.is_absolute()
    assert path.exists()

    if context is None:
        context = _worker_context
    assert context is not None

    try:
        text = read_all_text_from_file(path, logger=context.verbose_logger)
        if run_fixers:
            context.info(rf'Post-processing {path}')
            text = _run_fixers(context, path, text)
            write_text(path, text, logger=context.verbose_logger)
        return navigation.read_page(path.name, text) if context.theme != r'custom' else None

    except BaseException as e:
        context.info(rf'{type(e).__name__} raised while post-processing {path}')
        raise


def postprocess_html(context: Context, pages: typing.Sequence[Path]):
    """Runs the fixers over the pages generated by m.css. Any other HTML in the output belongs to the user."""
    assert context is not None
    assert isinstance(context, Context)

    included = set(filter_filenames(pages, context.html_include, context.html_exclude))
    # the sidebar and the previews are made from every page
    files = included if context.theme == r'custom' else pages
    if not files:
        return

    context.fixers = fixers.create_all()

    # largest first, so a big page isn't left until the end
    sizes = {file: file.stat().st_size for file in files}
    files = sorted(files, key=lambda file: sizes[file], reverse=True)

    threads = min(math.ceil(sum(sizes.values()) / _HTML_BYTES_PER_WORKER), len(files), context.threads, 16)
    context.info(rf'Post-processing {len(included)} HTML files on {threads} thread{"s" if threads > 1 else ""}...')
    data = []
    if threads > 1:
        with futures.ProcessPoolExecutor(
            max_workers=threads, initializer=_initialize_worker, initargs=(context,)
        ) as executor:
            jobs = [executor.submit(postprocess_html_file, file, file in included) for file in files]
            for future in futures.as_completed(jobs):
                try:
                    data.append(future.result())
                except:
                    try:
                        executor.shutdown(wait=False, cancel_futures=True)
                    except TypeError:
                        executor.shutdown(wait=False)
                    raise

    else:
        for file in files:
            data.append(postprocess_html_file(file, file in included, context))

    if context.theme != r'custom':
        navigation.write_navigation(context, [page for page in data if page is not None])


# ======================================================================================================================
# RUN
# ======================================================================================================================
