#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Tests for --launch.
"""

import importlib
import os
import subprocess
import sys
import time
import webbrowser

import pytest

from poxy.utils import Error

# 'from poxy import main' gives the function of the same name
poxy_main = importlib.import_module('poxy.main')


@pytest.fixture
def launch(monkeypatch, tmp_path):
    """runs main() in a directory with a space in its name, and returns the build and browser calls in order"""
    cwd = tmp_path / 'my docs'
    cwd.mkdir()
    monkeypatch.chdir(cwd)

    def runner(*argv, build=lambda **_: None, get=lambda: None, popen=lambda: None) -> list:
        calls = []
        monkeypatch.setattr(poxy_main, 'run', lambda **kwargs: (calls.append('build'), build(**kwargs)))
        monkeypatch.setattr(webbrowser, 'get', get)
        monkeypatch.setattr(subprocess, 'Popen', lambda command, **_: (popen(), calls.append(command[-1])))
        monkeypatch.setattr(sys, 'argv', ['poxy', *argv])
        try:
            poxy_main.main(invoker=False)
        except Error as err:
            calls.append(str(err))
        return calls

    return runner


def fail(*_, **__):
    raise Error('failed')


def test_the_index_page_is_opened_after_the_build(launch, tmp_path):
    build, url = launch('--launch')
    assert build == 'build'
    assert url.startswith('file:///') and url.endswith('/my%20docs/html/index.html')
    assert url == (tmp_path / 'my docs' / 'html' / 'index.html').as_uri()
    assert launch('--launch', '--output-dir=out')[1].endswith('/my%20docs/out/html/index.html')


def test_nothing_is_opened_without_the_option(launch):
    assert launch() == ['build']


def test_nothing_is_opened_when_the_build_fails(launch):
    assert launch('--launch', build=fail) == ['build', 'failed']


@pytest.mark.parametrize('option', ['--no-html', '--xmlonly'])
def test_html_is_required(launch, option):
    assert launch('--launch', option) == ['--launch needs HTML output']


def raise_browser_error():
    raise webbrowser.Error('x')


def raise_os_error():
    raise OSError('x')


@pytest.mark.parametrize('failure', [{'get': raise_browser_error}, {'popen': raise_os_error}], ids=['get', 'popen'])
def test_a_browser_that_does_not_open_is_an_error(launch, failure):
    build, error = launch('--launch', **failure)
    assert build == 'build'
    assert error.startswith('could not open ') and error.endswith(': x')


# prints, then stays open until the test closes it
BROWSER = """#!/bin/sh
echo noise
echo noise >&2
echo "$1" > "$0.opening"
mv "$0.opening" "$0.opened"
i=0
while [ ! -e "$0.closed" ] && [ $i -lt 300 ]; do sleep 0.1; i=$((i + 1)); done
"""


@pytest.mark.skipif(sys.platform == 'win32', reason='needs an executable script')
@pytest.mark.parametrize('arguments', ['', ' %s', ' %s &'], ids=['name', 'foreground', 'background'])
def test_the_browser_is_detached(tmp_path, arguments):
    browser = tmp_path / 'browser'
    browser.write_text(BROWSER)
    browser.chmod(0o755)
    opened = tmp_path / 'browser.opened'
    page = tmp_path / 'index.html'
    code = 'import pathlib, sys; from poxy.main import open_in_browser; open_in_browser(pathlib.Path(sys.argv[1]))'
    try:
        # returns when every process that has the pipes has exited
        result = subprocess.run(
            [sys.executable, '-c', code, str(page)],
            env={**os.environ, 'BROWSER': f'{browser}{arguments}', 'PYTHONPATH': os.pathsep.join(sys.path)},
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert (result.returncode, result.stdout, result.stderr) == (0, '', '')
        deadline = time.monotonic() + 20
        while not opened.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert opened.read_text().strip() == page.as_uri()
    finally:
        (tmp_path / 'browser.closed').touch()
