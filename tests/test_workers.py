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
import zipfile

import pytest

from poxy import git_tags, paths, workers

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
        ['--nocleanup', '--noassets', '--no-site-artefacts', '--keep-original-xml'],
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


def test_the_output_of_a_worker_is_decoded_as_utf8(monkeypatch):
    monkeypatch.setenv('PYTHONIOENCODING', 'cp1252')  # like a redirected stdout on windows
    script = r'import sys; print("\u65e5\u672c", flush=True); sys.stderr.buffer.write(b"a\xffb")'
    stdout, stderr = workers.start_worker([sys.executable, '-c', script]).communicate()
    assert stdout.strip() == '\u65e5\u672c'
    assert stderr == 'a\ufffdb'


def test_bug_report_contains_the_output_of_the_worker(monkeypatch, tmp_path):
    script = r'import sys; print("\u65e5\u672c"); sys.stderr.buffer.write(b"a\xffb"); sys.exit(3)'
    monkeypatch.setattr(poxy_main, 'worker_command', lambda *_: [sys.executable, '-c', script])
    monkeypatch.setattr(paths, 'BUG_REPORT_DIR', tmp_path / 'bug_report')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, 'argv', ['poxy', '--bug-report'])
    poxy_main.main(invoker=False)
    with zipfile.ZipFile(tmp_path / 'poxy_bug_report.zip') as file:
        assert file.read('poxy_bug_report/stdout.txt').decode() == '\u65e5\u672c\n'
        assert file.read('poxy_bug_report/stderr.txt').decode() == 'a\ufffdb'
        assert 'returncode: 3\n' in file.read('poxy_bug_report/metadata.txt').decode()


def test_ctrl_c_exits_without_a_traceback(monkeypatch, capsys):
    def interrupt():
        raise KeyboardInterrupt

    monkeypatch.setattr(poxy_main.colorama, 'init', lambda: None)
    with pytest.raises(SystemExit) as excinfo:
        poxy_main._invoker(interrupt)
    assert excinfo.value.code == 130
    assert capsys.readouterr().err == ''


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
