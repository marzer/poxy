# Changelog

## v1.1.0 - 2027-01-01

- fixed links to documented symbols having brighter underlines than other links
- fixed links in code being bold
- fixed links to files in the repository on the `main_page` and `changelog`
- fixed links to the project's own documentation opening in a new tab
- fixed `[@user]` links in markdown losing their names
- fixed adjacent links like `[a] [b]` in markdown becoming one link
- fixed missing syntax highlighting for some languages in markdown code fences
- added command-line option `--launch`
- added `banner` and `redirects` config options
- added support for a banner and badges at the top of a `main_page` written for GitHub
- added the title of the page to the header when it scrolls out of view
- changed lists of `@subpage` links to look like the index pages

## v1.0.0 - 2026-12-29

- fixed pages being wider than the screen on phones
- fixed the content moving sideways between pages with and without a scrollbar
- fixed pages not being navigable with the keyboard
- fixed various contrast issues in both themes
- fixed the search showing the help text for some queries without results
- fixed the theme missing from the 404 page, and when JavaScript was disabled
- fixed the default theme being saved as the reader's choice
- fixed lightbox captions of tall images being off-screen
- fixed SVG images losing their size, alternative text and lightbox
- fixed tables of contents losing entries when a page skipped a heading level
- fixed keycap and multi-part emoji
- fixed Open Graph `meta_tags`
- fixed incorrect spacing in types and function signatures
- fixed complex trailing return types being mangled on some doxygen versions
- fixed concepts missing from groups
- fixed namespaces being pruned when only their concepts were documented
- fixed `inline_namespaces` being ignored on the page of the parent namespace
- fixed links to the values of enums documented on another page
- fixed the URLs of directory pages depending on the path of the checkout
- fixed macros in named member groups missing from the Macros page
- fixed named member groups in `implementation_headers`
- fixed enums from tagfiles not being highlighted
- fixed missing and incorrect C++23 feature test macros
- fixed `macros` not overriding feature test macros
- fixed builds hanging on code blocks with calls like `glm::vec3(1.0f)`
- fixed code blocks being moved before the text that introduced them
- fixed square-bracket tags, tab markers and arrows being replaced in code
- fixed `<T>` disappearing from text with square-bracket tags
- fixed `[set_parent_parent_*]` tags being ignored
- fixed `autolinks` being applied in scripts, comments and SVGs
- fixed built-in autolinks overriding `autolinks` and links to the project's symbols
- fixed empty elements (e.g. font icons) being removed
- fixed missing spaces between adjacent code spans, formulas and links
- fixed headings and `@par` titles being cut off by `#MACRO` references and markup
- fixed anchors starting with `md_` being removed
- fixed duplicate heading anchors in markdown files with the same name
- fixed code, formulas and diagrams in markdown being modified
- fixed horizontal rules in markdown being read as headings
- fixed GitHub-style heading links in markdown
- fixed lists of links in markdown being removed as a table of contents
- fixed markdown that was not UTF-8 resulting in an empty page
- fixed byte order marks breaking changelog titles and blog front matter
- fixed line breaks in `description` and `aliases`
- fixed `@` in the titles of custom pages, blogs and tags
- fixed `main_page` and `changelog` not finding files with names like `Readme.md`
- fixed `gitlab` not accepting projects in subgroups
- fixed missing badges for licenses like `GPL-3.0-or-later`
- fixed an error when `favicon` and `extra_files` named the same file
- fixed `html` and `xml` being deleted by builds that did not write them, or that had a config error
- fixed `warnings.enabled = false` not disabling poxy's own warnings
- fixed warnings losing parameter names and overload candidates
- fixed some errors from doxygen and m.css not being reported
- fixed unreadable error messages for invalid configs
- fixed missing and incorrect documentation for some config options
- fixed blog excerpts mangling inline code and showing `@ref` and `[TOC]`
- fixed renamed blog posts reappearing in feeds
- fixed links to files in the directory of a blog post
- fixed hidden files being published with blog posts
- fixed `poxyblog` suggesting to overwrite a different post
- fixed `--git-tags` failing at random in projects with submodules
- fixed `--git-tags` modifying `.git/config`
- fixed `--git-tags` with date tags and floating major version tags
- fixed `--git-tags` continuing to run after the terminal was closed
- fixed crashes on program output that was not UTF-8
- fixed `Ctrl+C` printing a traceback
- fixed simultaneous builds of the same config interfering with each other
- fixed poxy failing when another user of the machine had already run it
- fixed doxygen not running when installed with snap or mise
- fixed incorrect names of generated pages on macOS
- fixed empty markdown pages on Windows
- fixed formulas and `@dotfile` graphs with non-ASCII text on Windows
- fixed the Windows version of doxygen being used on WSL
- added a sidebar with the pages, modules, namespaces, classes and concepts of the project
- added config options `accent`, `community` and `sidebar`
- added `auto` as a value for `theme`
- added previews of symbols when hovering over links
- added filters and previews to the search results
- added a close button to the search on narrow screens
- added `Ctrl+K` and `/` as shortcuts for the search
- added copy buttons to code blocks
- added a print-friendly layout
- added definitions and "Used by" lists to concept pages
- added `requires` clauses to classes and functions
- added links to concepts in template parameters and constraints
- added links to cppreference.com for the standard concepts
- added the C++26 feature test macros
- added a warning for nested `implementation_headers`
- redesigned the page layout and themes
- improved page load times, mostly on large projects
- changed the anchors of members to their names, e.g. `#push_back`
- changed the names of the CSS variables available to custom `stylesheets`
- changed function signatures to use the code font
- changed the table of contents to be collapsed on narrow screens
- changed `#include` directives to omit the source directory when `sources.strip_paths` is not set
- changed the `ignore` options to match paths relative to the config file
- changed `--git-tags` to use `warnings.treat_as_errors` from the default branch for all versions
- changed a missing `logo`, unknown names in `navbar` and unterminated blog front matter to be errors
- deprecated config options `defines`, `code_blocks.string_literals` and `code_blocks.numeric_literals`
- removed the `Tab` shortcut for the search

## v0.28.0 - 2026-12-22

- fixes `--git-tags` and `--bug-report` starting a different `poxy` when another one was first on the `PATH`
- fixed `--git-tags` failing with abbreviated arguments and with `--output-dir=<path>`
- fixed `--git-tags` not restoring a detached `HEAD`
- fixed `--git-tags` succeeding when the default branch failed to build
- fixed `--git-tags` failing without a network connection, a remote or `origin/HEAD`
- fixed `--git-tags` merging remote changes into the local default branch
- fixed `--git-tags` including untracked files and newer submodules in older versions
- fixed `--git-tags` breaking the links to assets and changelogs in older versions
- fixed `--git-tags` skipping older versions when the config had moved
- fixed `--git-tags` running the `post` commands of the checked-out branch
- fixed `--git-tags` hiding warnings and error messages
- fixed `--git-tags` not building in parallel
- fixed various bottlenecks in `--git-tags`
- fixed `--git-tags` not allowing uncommitted changes on the head branch
- fixed m.css being run with a different python interpreter
- fixed the feed link in the page footer being replaced with plain text
- fixed the feed being linked when every post was a draft
- fixed draft posts being built when a source path contained the blog directory
- fixed `blog` being ignored in `navbar`
- fixed images in a blog post's code spans being replaced with HTML
- fixed HTML files in `extra_files` being post-processed
- fixed links relative to the website root being removed
- fixed `[tags]` matching the start of longer words in square brackets
- fixed `[parent_parent_*]` tags changing the target of the tags after them
- fixed the flag emoji
- fixed lists being left outside a `@see` or `@note` block when a blank line came before them
- fixed `!123` in changelogs linking to a list of pull requests
- fixed `#`, `!` and `@` in changelog code, links, colours and email addresses being linked
- fixed decimal, short and long numeric entities in markdown
- fixed entities in markdown code being decoded
- fixed comments in `@code` blocks in markdown being read as headings
- fixed table of contents directives in markdown code being modified
- fixed markdown with non-ASCII characters crashing doxygen's input filter in some locales
- fixed `name`, `description` and other metadata not being escaped in `<meta>` tags
- fixed `html_header` being unescaped and re-indented
- fixed page titles not being escaped in the navbar
- fixed a crash when `name` contained a slash
- fixed two `pages` with the same id overwriting each other
- fixed `autolinks` with a top-level `|` matching inside words
- fixed `autolinks` matching inside HTML entities
- fixed builds never finishing when an `autolinks` pattern matched an empty string
- fixed `sources.strip_includes` having no effect when only part of a path was stripped
- fixed a crash when an inline code block was followed by nested formatting or an image
- fixed implementation header paths being replaced inside longer paths
- fixed variables losing part of their type when a keyword was last in it
- fixed a crash when a user-defined section had an empty header
- fixed operators and string literals being merged with the code after them
- fixed duplicate and missing ids in inlined SVGs
- fixed HTTP error pages being used as downloaded fonts and stylesheets
- fixed cached tagfiles being reused a year later
- fixed two config directories sharing a temporary directory
- fixed temporary directories not being deleted when the config was invalid
- fixed malformed TOML, invalid regular expressions and invalid `cpp` values being reported as internal bugs
- fixed options with the wrong type being reported as blank
- fixed the order of pages depending on the location of the temporary directory
- fixed missing local file in `tagfiles` not being treated as an error
- added support for `python -m poxy`
- added support for doxygen 1.18.0
- added official support for Python 3.14
- added highlighting of the current section in the table of contents on wide screens
- improved build times, mostly on large projects

## v0.27.2 - 2026-10-15

- fixed the wrong version being reported after `pip install --target`
- fixed the sdist missing most of the test suite
- fixed `--help` showing the `--squash-patches` default twice
- fixed a crash when the CPU count is unknown
- fixed m.css's licence file missing from the wheel and sdist

## v0.27.1 - 2026-09-06

- fixed some URL determinism issues with blog post titles

## v0.27.0 - 2026-09-05

- fixed various documentation issues
- fixed blog tag index layout issues
- added click-to-enlarge overlays for content images, plus the `lightbox` config option to turn them off
- added the `@youtube` alias for embedding videos

## v0.26.0 - 2026-09-05

- fixed markdown heading 'autodoc' using doxygen's unstable algorithm, replaced with a better implementation
- fixed an indented code block being read as a heading
- fixed `poxy_changelog.html` being named `md_poxy_changelog.html` on some doxygen versions
- fixed `sources.strip_paths` being ignored entirely when a config had no `[sources]` table
- fixed `poxyblog --version` exiting with an error instead of printing the version
- fixed `poxyblog` writing to `./blog` rather than the blog directory poxy reads from
- fixed `poxyblog` accepting a multi-line title, and generating filenames poxy would later reject
- fixed blog post images being resolved by basename
- fixed markdown heading anchors sharing doxygen's global section-label namespace
- fixed a markdown page's title heading being labelled, which renamed the page's output file
- fixed an explicit `{#label}` on a blog post's or changelog's title heading being discarded
- fixed a markdown in-page anchor link rendering its label twice on doxygen 1.17.0
- added blog front matter (TOML, fenced by `+++`) with `title`, `date`, `slug`, `draft`, `description`, `tags` and `aliases`
- added blog post directories, so a post's images and other media can live beside its text
- added a blog index page, tag pages, per-post date/tag bylines, excerpts and prev/next navigation
- added `feed.xml` (RSS 2.0), `sitemap.xml` and `404.html`
- added the `blog`, `site_url` and `sitemap` config options
- added `--drafts`
- dropped support for doxygen 1.9.7 (poxy now warns when it is used)

## v0.25.1 - 2026-08-05

- fixed `#MACRO` refs not working from page bodies

## v0.25.0 - 2026-07-23

- added `[[post]]` config option for post-build scripting
- fixed missing beautifulsoup4 version floor causing ImportError with bs4 < 4.13

## v0.24.1 - 2026-06-26

- fixed confusing diagnostics when m.css crashes due to malformed doxygen markup

## v0.24.0 - 2026-06-10

- fixed malformed HTML when a markdown list was the first thing in a `@see` block
- fixed minor style issues
- added `@tabs` command
- added `pages` config option for inlining other HTML content (e.g. coverage reports)

## v0.23.0 - 2026-05-25

- modernized themes

## v0.22.0 - 2026-05-24

- relaxed documentation requirements so that documented children in undocumented parents are not pruned from the output (i.e. it is now leaf-based)
- added a top-level Macros page to make `#defines` more discoverable

## v0.21.0 - 2026-05-24

- fixed malformed TAGFILES crashing the parser
- fixed markdown titles with backticks (`\``) crashing the parser
- fixed various bugs in the "implementation headers" feature
- fixed path ignore filter being ignored
- fixed internal #id links not resolving in some circumstances
- fixed tagfile inconsistencies between doxygen versions
- fixed various TOC rendering bugs
- fixed various markdown parsing bugs
- fixed crash due to overlong XML file paths (#21)
- normalized XML output across doxygen versions 1.9.3 - 1.17.0 (typedefs, concepts, programlisting, tagfiles)
- added a doxygen version-support policy (hard error below 1.9.3, warning above 1.17.0)

## v0.20.1 - 2025-12-24

- disabled Doxygen's IMPLICIT_DIR_DOCS (a.k.a. Doxygen's `HAVE_DOT`) (#41) (@fwerner)

## v0.20.0 - 2025-10-07

- added config option `dot` (a.k.a. Doxygen's `HAVE_DOT`)

## v0.19.8 - 2025-09-24

- fixed additional libgs.so lookup issues
- updated m.css

## v0.19.7 - 2025-07-08

- fixed various issues related to CHANGELOG and README handling
- fixed page tables of contents being broken on some newer versions of Doxygen

## v0.19.6 - 2025-06-28

- fixed code blocks losing their file type with some versions of doxygen

## v0.19.4 - 2024-12-24

- fixed minor issues on Python 3.8

## v0.19.3 - 2024-11-11

- fixed crash with nested C-style enums without a name (#39) (@tim-janik)
- fixed `POXY_IMPLEMENTATION_DETAIL_IMPL` appearing in HTML in some circumstances

## v0.19.1 - 2024-10-30

- fixed `ModuleNotFoundError` error in Python 3.12 (#38) (@dekinet)

## v0.19.0 - 2024-09-15

- fixed crash when using simple type specifiers in friend declarations (#37) (@benjaminulmer)
- added workaround for [this issue](https://github.com/mosra/m.css/issues/239) introduced in Doxygen 1.9.7
- added auto-linking for various cppreference.com pages
- made `--bug-report` keep a copy of the original (pre-pre-processed?) XML
- updated m.css

## v0.18.0 - 2024-08-03

- added config option `excluded_symbols` (a.k.a. Doxygen's `EXCLUDE_SYMBOLS`) (#36) (@Guekka)

## v0.17.2 - 2024-06-16

- fixed qualified return types appearing squashed together without whitespace in some circumstances
- fixed performance regression in post-process step
- updated m.css
- minor style fixes

## v0.17.1 - 2024-06-14

- fixed `'tuple' object has no attribute 'week'` error on Python &lt;= 3.8

## v0.17.0 - 2024-04-21

- added arguments `--min-version` and `--squash-patches` for more control over `--git-tags` mode

## v0.16.0 - 2024-01-28

- added multi-version mode argument `--git-tags`
- added colour to output

## v0.15.0 - 2023-12-08

- added config option `main_page` (a.k.a. `USE_MDFILE_AS_MAINPAGE`)
- fixed searching for `CHANGELOG` too far up the directory heirarchy (now stops when a `.git` folder is encountered)

## v0.14.0 - 2023-11-25

- added the use of `*` wildcards in `implementation_headers`

## v0.13.9 - 2023-09-10

- fixed crash on Doxygen &lt;= 1.8.17 (#33) (@tim-janik)

## v0.13.8 - 2023-09-09

- fixed regression for Python &lt;= 3.8 (#32) (@tim-janik)

## v0.13.7 - 2023-08-17

- fixed minor syntax highlighting issues

## v0.13.6 - 2023-08-10

- update m.css to fix libgs.so lookup (#31) (@wroyca, @mosra)

## v0.13.5 - 2023-08-09

- fixed `--bug-report` regression (#29) (@wroyca)

## v0.13.4 - 2023-08-06

- fixed excessive `template<>` noise in details views

## v0.13.3 - 2023-08-01

- fixed floating TOCs sometimes clipping off the bottom of the screen when the viewport was vertically narrow

## v0.13.2 - 2023-07-31

- fixed doxygen's `@ref` links to `#id` anchors on the same page being treated as external links
- added auto-linking for C++ [named requirements](https://en.cppreference.com/w/cpp/named_req)
- minor style fixes

## v0.13.1 - 2023-07-29

- fixed crash regression with Doxygen 1.9.7
- fixed issues with \[tag\] substitution
- minor style fixes

## v0.13.0 - 2023-07-28

- migrated to `pyproject.toml`
- fixed footer being off-center (#24) (@wroyca)
- fixed redundant `auto` in trailing return types (#26) (@wroyca)
- added config option `sponsor`
- added config option `twitter`

## v0.12.7 - 2023-07-27

- allowed the use of square-bracket \[tags\] in more places

## v0.12.6 - 2023-07-25

- fixed overlong `template<>` lines in summary views
- fixed function parameter names greedily wrapping in details tables

## v0.12.5 - 2023-07-20

- fixed overlong `template<>` lines in page headers (they now wrap)

## v0.12.4 - 2023-03-23

- fixed changelog not auto-linking with some versions of Doxygen

## v0.12.3 - 2023-02-09

- fixed backwards-incompatible use of a newer `argparse` feature on Python &lt;= 3.8 (#20) (@fwerner)

## v0.12.2 - 2023-02-08

- switched default TOML lib to `tomli`

## v0.12.1 - 2022-11-22

- fixed `github` and `gitlab` config options not accepting periods (`.`)

## v0.12.0 - 2022-11-13

- fixed `AttributeError` during XML post-processing (#17) (@wroyca)
- added command-line option `--bug-report`
- improved diagnostic text in some areas

## v0.11.1 - 2022-10-23

- fixed crash when using `<a>` tags in navbar

## v0.11.0 - 2022-10-21

- added syntax highlighting for functions
- improved syntax highlighting of typenames

## v0.10.2 - 2022-10-16

- fixed crash when tagfile is disabled
- fixed a few syntax highlighting edge-cases
- fixed non-determinism in XML output formatting
- improved performance of syntax highlighting post-process
- minor style fixes

## v0.10.1 - 2022-10-15

- minor style fixes

## v0.10.0 - 2022-10-14

- fixed `static` keyword sometimes appearing twice on variables
- fixed `constexpr` keyword sometimes leaking into variable type
- fixed newer versions of pygments adding unnecessary markup to whitespace
- fixed malformed trailing return types in some circumstances
- fixed changelog page sometimes not having a table-of-contents
- added support for C++20's `constinit`
- added fallback to `tomllib` or `tomli` if `pytomlpp` is not available
- added command-line options `--html`, `--no-html`
- added command-line options `--xml`, `--no-xml`
- added command-line option `--no-werror`
- added `CHANGES` to the set of candidate changelog filenames
- deprecated command-line option `--xmlonly`
- removed command-line option `--doxygen`

## v0.9.1 - 2022-10-04

- fixed SVG inlining not preserving original image class attributes
- fixed `ValueError` when reading some SVG files
- fixed `navbar` option allowing duplicates
- fixed custom navbar items always being transformed to lowercase
- fixed navbar generating links to empty pages
- added `concepts` to the default set of links in `navbar`
- added `navbar` values `all` and `default`
- reduced I/O churn during HTML post-processing
- removed command-line option `--dry`

## v0.9.0 - 2022-10-03

- added support for C++20 concepts

## v0.8.2 - 2022-10-01

- added post-process to inline all local SVGs
- minor style fixes

## v0.8.1 - 2022-09-30

- minor style fixes

## v0.8.0 - 2022-09-29

- added config option `gitlab` (#13) (@wroyca)
- added ixx module extension in source patterns (#11) (@wroyca)
- added support for multi-codepoint emojis
- improved `doxygen.exe` location discovery on Windows
- improved `CHANGELOG` location discovery
- moved all poxy assets in the generated HTML to `html/poxy`
- self-hosted google fonts in generated HTML (instead of requiring additional HTTP requests on page load) (#6)
- removed ability to override m.css implementation
- removed legacy support for reading config options from neighbouring Doxyfiles
- overhauled the light theme
- many minor style fixes and tweaks

## v0.7.1 - 2022-08-17

- fixed crash on python &lt;= 3.8 (#9) (@wroyca)

## v0.7.0 - 2022-08-16

- fixed some `<link>`, `<meta>` and `<script>` tags not being included in `<head>` when a file was excluded from post-processing
- added `theme` command-line option
- added `html_header` config option option
- added automatic generation of github links in changelog when config option `github` is set
- added new light theme
- added dynamic switch for dark/light theme
- removed text from github icon on navbar (#5) (@wroyca)
- removed excessive spacing between article sections (#5) (@wroyca)
- many minor style fixes and tweaks

## v0.6.1 - 2022-08-16

- fixed multi-row navbar occluding page content (#3) (@wroyca)

## v0.6.0 - 2022-08-14

- fixed malformed error messages in some circumstances
- added builtin C++ standard macros for C++23
- added `changelog` config option
- updated cppreference.com tagfile

## v0.5.7 - 2022-05-17

- fixed being able to pass >= 33 threads to Doxygen's `NUM_PROC_THREADS`

## v0.5.6 - 2022-05-14

- fixed path error when using `--dry`
- fixed `friend` keyword sometimes leaking into function return types
- added additional language code block aliases
- added `--nocleanup` to `--help` output
- added support for C++20's `consteval` keyword

## v0.5.5 - 2022-04-16

- fixed C++20 concepts causing a crash in m.css (they are now skipped with a warning) (#1) (@jake-arkinstall)

## v0.5.4 - 2022-04-15

- updated m.css
- updated emoji database

## v0.5.3 - 2021-12-12

- fixed Doxygen bug that would sometimes treat keywords like `friend` as part of a function's return type
- Blacklisted schema 0.7.5 because [it's broken](https://github.com/keleshev/schema/issues/272)

## v0.5.2 - 2021-11-02

- fixed over-eager link-replacement for internal `#anchor` links
- added command-line options `--ppinclude` and `--ppexclude`

## v0.5.1 - 2021-10-09

- fixed over-eager link replacement causing text to be deleted

## v0.5.0 - 2021-09-11

- fixed a crash during HTML post-processing
- fixed `implementation_headers` not working when paths use backslashes
- added warnings when `implementation_headers` doesn't match anything

## v0.4.5 - 2021-06-08

- added command-line option `--xmlonly`

## v0.4.3 - 2021-05-31

- fixed regression in `[code_blocks]` functionality
- fixed minor issues in syntax highlighter
- added symbols from doxygen tagfiles to the syntax highlighter
- minor style tweaks

## v0.4.1 - 2021-05-30

- fixed `.dirs` being glommed as source paths
- added config option `scripts`
- added config option `stylesheets`
- added config option `jquery`
- added `custom` theme
- added ability to use `HOME.md` as main page
- added additional fix for inline `<code>` blocks
- added `.poxy-toc` to table-of-contents elements
- added floating page table-of-contents
- removed m.css favicon fallback
- made improvements to the `light` and `dark` themes
- updated C++ doxygen tagfile

## v0.4.0 - 2021-05-29

- added config option `theme`
- added version number to CSS and javascript filenames to prevent browser cache issues
- added `POXY_IMPLEMENTATION_DETAIL(...)` magic macro
- added `POXY_IGNORE(...)` magic macro
- fixed alignment of nested images inside detail blocks

## v0.3.4 - 2021-05-28

- added basic `using` alias detection to syntax highlighter
- added missing badges for C++23, 26 and 29

## v0.3.3 - 2021-05-23

- fixed sorting of namespace and group members
- fixed m.css failing with new versions of doxygen due to `Doxyfile.xml`
- added google structured data to `\pages`

## v0.3.2 - 2021-05-19

- fixed formatting of `<meta>` tags
- added config option `author`
- added config option `robots`
- added markup tag `[p]`
- added markup tag `[center]`

## v0.3.1 - 2021-05-13

- added config option `macros`
- added command-line option `--version`

## v0.3.0 - 2021-05-09

- Improved handling of m.css and Doxygen warnings and errors
- added command-line option `--doxygen`
- added command-line option `--werror`
- added markup tag `[set_parent_class]`
- added markup tag `[add_parent_class]`
- added markup tag `[remove_parent_class]`
- added config option `images`
- added config option `examples`
- added ability to specify tagfiles as URIs

## v0.2.1 - 2021-05-07

- fixed some minor autolinking issues

## v0.2.0 - 2021-05-06

- added config option `source_patterns`

## v0.1.2 - 2021-05-02

- fixed the Z-order of the nav bar being higher than the search overlay
- added `NDEBUG` to the default set of defines

## v0.1.1 - 2021-04-26

- added an additional cleanup step to the HTML postprocessor

## v0.1.0 - 2021-04-26

First public release :tada:
