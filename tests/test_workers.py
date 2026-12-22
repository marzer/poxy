#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Tests for the poxy processes started by --git-tags and --bug-report (poxy.workers).
"""

import importlib
import os
import subprocess
import sys

import pytest

from poxy import git_tags, paths

# 'from poxy import main' gives the function of the same name
poxy_main = importlib.import_module('poxy.main')


@pytest.fixture
def run_main(monkeypatch):
    """runs main() with some arguments and returns the keyword arguments it passed to run()"""

    def runner(*argv) -> dict:
        calls = []
        monkeypatch.setattr(poxy_main, 'run', lambda **kwargs: calls.append(kwargs))
        monkeypatch.setattr(sys, 'argv', ['poxy', *argv])
        poxy_main.main(invoker=False)
        assert len(calls) == 1
        return calls[0]

    return runner


@pytest.mark.parametrize(
    'argv',
    [
        [],
        ['docs/poxy.toml'],
        ['--no-html', '--xml'],
        ['--xmlonly'],
        ['--ppinclude=-x$', '--ppexclude', '^a b'],
        ['--theme=light', '--threads', '3'],
        ['--werror', '--drafts'],
        ['--no-werror', '--no-drafts'],
        ['--nocleanup', '--noassets', '--xml-v2', '--no-site-artefacts', '--keep-original-xml'],
        ['--dra', '--thr=2'],
    ],
)
def test_a_worker_gets_the_options_of_its_parent(run_main, monkeypatch, argv):
    commands = []
    monkeypatch.setattr(git_tags, 'build_all_versions', lambda args: commands.append(git_tags.worker_command(args)))
    monkeypatch.setattr(sys, 'argv', ['poxy', '--git-tags', '--verbose', '--output-dir=parent', *argv])
    poxy_main.main(invoker=False)
    interpreter, script, *worker_argv = commands[0]
    assert interpreter == sys.executable
    assert os.path.isfile(script)

    expected = run_main(*argv)
    actual = run_main(*worker_argv)
    assert actual.pop('worker') is True and expected.pop('worker') is False
    assert actual.pop('config_path').resolve() == expected.pop('config_path').resolve()
    assert actual == expected


def test_the_package_runs_by_path(tmp_path):
    # a module of the user that shares its name with an import of poxy must not be picked up
    (tmp_path / 'schema.py').write_text('raise RuntimeError\n')
    result = subprocess.run(
        [sys.executable, str(paths.PACKAGE / '__main__.py'), '--version'],
        cwd=tmp_path,
        capture_output=True,
        encoding='utf-8',
    )
    assert result.returncode == 0, result.stderr


def test_the_package_runs_by_name(tmp_path):
    subprocess.run([sys.executable, '-m', 'poxy', '--version'], cwd=tmp_path, check=True, capture_output=True)
