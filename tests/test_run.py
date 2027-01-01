#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Unit tests for the programs that a build starts, and the warnings found in their output (poxy.run). Nothing here
runs doxygen or m.css.
"""

import json
import subprocess
import sys
import typing
from types import SimpleNamespace

import pytest
from utils import make_context

from poxy.run import extract_warnings, run_post_build_commands, run_program, write_redirects
from poxy.utils import Error, WarningTreatedAsError


@pytest.mark.parametrize(
    'output,warnings',
    [
        # doxygen
        ('/src/a.h:12: warning: Found unknown command `\\foo\'', ["/src/a.h:12: Found unknown command `\\foo'"]),
        ('C:/src/a.h:12: warning: text\r', ['C:/src/a.h:12: text']),
        ('/src/a.h:12: error: text', ['/src/a.h:12: text']),
        ('warning: Tag X has become obsolete.', ['Tag X has become obsolete.']),
        ('error: tag INPUT: input source is not readable', ['tag INPUT: input source is not readable']),
        # m.css
        ('WARNING:root:a.xml: text', ['a.xml: text']),
        (
            'ERROR:root:a.xml: XML parse error, skipping whole file: x',
            ['a.xml: XML parse error, skipping whole file: x'],
        ),
        ('CRITICAL:root:a.xml: unknown <ref> kind x', ['a.xml: unknown <ref> kind x']),
        ('WARNING:root:text', ['text']),
        ('WARNING:root:image a.png does not exist or is not a file', ['image a.png did not exist or was not a file']),
        ('WARNING:root:a.xml: bad markup. Skipping it...', ['a.xml: bad markup.']),
        # ignored
        ('WARNING:root:a.xml: inline code has multiple lines, fallback to a code block', []),
        ('Warning: libgs not found', []),
        # not warnings
        ('DEBUG:root:a.xml: parsing', []),
        ('Parsing file /src/a.h...', []),
        ('', []),
    ],
)
def test_extract_warnings(output, warnings):
    assert extract_warnings({'stdout': '', 'stderr': output}) == warnings


def test_extract_warnings_keeps_the_lines_that_name_the_subject():
    output = """\
a.h:12: warning: The following parameters of f(int a, int b) are not documented:
  parameter 'a'
  parameter 'b'
a.cpp:3: warning: no matching class member found for
  void c::f()
Possible candidates:
  'void c::f(int)' at line 5 of file a.h
Generating XML output...
  not part of a warning
WARNING:root:a.xml: inline code has multiple lines, fallback to a code block
  not part of a warning
b.h:1: warning: text"""
    assert extract_warnings({'stderr': output}) == [
        "a.h:12: The following parameters of f(int a, int b) are not documented:\n  parameter 'a'\n  parameter 'b'",
        'a.cpp:3: no matching class member found for\n  void c::f()\n'
        "Possible candidates:\n  'void c::f(int)' at line 5 of file a.h",
        'b.h:1: text',
    ]


def python(code: str) -> list:
    return [sys.executable, '-c', code]


def test_run_program_replaces_bytes_that_are_not_utf8(tmp_path):
    outputs = run_program(make_context(tmp_path), 'x', python(r"import sys; sys.stdout.buffer.write(b'caf\xe9')"))
    assert outputs == {'stdout': 'caf\N{REPLACEMENT CHARACTER}', 'stderr': ''}


def test_a_failed_program_has_the_stderr_in_the_exception(tmp_path):
    with pytest.raises(subprocess.CalledProcessError) as info:
        run_program(make_context(tmp_path), 'x', python("import sys; sys.exit('reason')"))
    assert info.value.stderr == 'reason'


# ----------------------------------------------------------------------------------------------------------------------
# post-build commands
# ----------------------------------------------------------------------------------------------------------------------


def post_build(tmp_path, *commands, options='', **kwargs):
    """a context with one [[post]] table. the config directory is not the output directory"""
    for name in ('config', 'output'):
        (tmp_path / name).mkdir()
    # a json array of strings is also a toml array
    config = f'[[post]]\ncommands = {json.dumps(commands)}\n{options}\n'
    return make_context(tmp_path / 'config', config, output_dir=tmp_path / 'output', **kwargs)


WRITE_ENVIRONMENT = (
    "import json, os; json.dump({k: v for k, v in os.environ.items() if k.startswith('POXY_')}, open('env.json', 'w'))"
)


@pytest.mark.parametrize('output_xml', [False, True])
def test_post_build_commands_get_the_paths_as_variables(tmp_path, monkeypatch, output_xml):
    for name in ('POXY_HTML_DIR', 'POXY_XML_DIR'):
        monkeypatch.delenv(name, raising=False)
    context = post_build(tmp_path, python(WRITE_ENVIRONMENT), output_xml=output_xml)
    run_post_build_commands(context)
    env = json.loads((tmp_path / 'output/env.json').read_text(encoding='utf-8'))
    expected = {
        'POXY_OUTPUT_DIR': str(tmp_path / 'output'),
        'POXY_CONFIG_DIR': str(tmp_path / 'config'),
        'POXY_CONFIG_PATH': str(tmp_path / 'config/poxy.toml'),
        'POXY_HTML_DIR': str(tmp_path / 'output/html'),
    }
    if output_xml:
        expected['POXY_XML_DIR'] = str(tmp_path / 'output/xml')
    assert {k: env.get(k) for k in expected} == expected
    assert ('POXY_XML_DIR' in env) == output_xml


@pytest.mark.parametrize('directory', ['output', 'config'])
def test_post_build_working_directory(tmp_path, directory):
    context = post_build(tmp_path, python("open('x', 'w')"), options=f"working_directory = '{directory}'")
    run_post_build_commands(context)
    assert [p.parent.name for p in tmp_path.glob('*/x')] == [directory]


def test_post_build_commands_use_the_shell_only_if_asked(tmp_path):
    command = 'echo a > x && echo b > y'
    context = post_build(tmp_path, command, options='shell = true')
    run_post_build_commands(context)
    assert sorted(p.name for p in (tmp_path / 'output').iterdir()) == ['x', 'y']


def test_a_string_command_without_a_shell_is_split_into_arguments(tmp_path):
    code = "import sys; open(sys.argv[1], 'w')"
    command = ' '.join(f'"{arg}"' for arg in (sys.executable.replace('\\', '/'), '-c', code, 'a && b'))
    run_post_build_commands(post_build(tmp_path, command))
    assert (tmp_path / 'output/a && b').is_file()


FAILURES = pytest.mark.parametrize(
    'command,options',
    [
        (python('import sys; sys.exit(3)'), ''),
        (python('import time; time.sleep(60)'), 'timeout = 0.2'),
        (['poxy-no-such-program'], ''),
    ],
    ids=['exit code', 'timeout', 'missing program'],
)


@FAILURES
def test_a_failed_post_build_command_is_an_error(tmp_path, command, options):
    context = post_build(tmp_path, command, python("open('x', 'w')"), options=options)
    with pytest.raises(Error, match='post-build command failed'):
        run_post_build_commands(context)
    assert not (tmp_path / 'output/x').exists()


@FAILURES
def test_allow_failure_continues_with_the_next_command(tmp_path, command, options):
    context = post_build(tmp_path, command, python("open('x', 'w')"), options=f'allow_failure = true\n{options}')
    run_post_build_commands(context)
    assert (tmp_path / 'output/x').is_file()


def test_allow_failure_is_an_error_if_warnings_are_errors(tmp_path):
    command = python('import sys; sys.exit(3)')
    context = post_build(tmp_path, command, options='allow_failure = true', treat_warnings_as_errors=True)
    with pytest.raises(WarningTreatedAsError, match='post-build command failed'):
        run_post_build_commands(context)


@pytest.mark.parametrize(
    'old,new,message',
    [
        ('old.html', 'missing.html#a', '"old.html" would redirect to a missing missing.html'),
        ('a.html', 'b.html', '"a.html" would overwrite'),
        ('missing.html#a', 'b.html', 'there is no page for "missing.html#a"'),
    ],
)
def test_a_redirect_that_cannot_work_is_an_error(tmp_path, old, new, message):
    for page in ('a.html', 'b.html'):
        (tmp_path / page).touch()
    context = typing.cast(typing.Any, SimpleNamespace(html_dir=tmp_path, redirects={old: new}))
    with pytest.raises(Error, match=f'^redirects: {message}'):
        write_redirects(context)


def test_a_redirect_can_go_to_another_website(tmp_path):
    context = typing.cast(typing.Any, SimpleNamespace(html_dir=tmp_path, redirects={'a.html': 'https://b.test/'}))
    write_redirects(context)
    assert 'url=https://b.test/"' in (tmp_path / 'a.html').read_text(encoding='utf-8')
