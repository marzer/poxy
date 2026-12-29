#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Functions for starting other poxy processes.
"""

import argparse

from . import paths
from .utils import *


def worker_command(
    args: argparse.Namespace, *worker_args, config: typing.Optional[Path] = None, threads: typing.Optional[int] = None
) -> list:
    """The command line of a poxy process with the same build options as this one, plus worker_args."""
    options = {**vars(args), **({} if threads is None else {r'threads': threads})}
    # the 'poxy' on the PATH can be a different installation
    command = [sys.executable, str(Path(paths.PACKAGE, r'__main__.py')), r'--worker', *worker_args]
    for name in (r'html', r'xml', r'werror', r'drafts'):
        value = options[name]
        if value is not None:
            command.append(rf'--{name}' if value else rf'--no-{name}')
    for name in (r'nocleanup', r'noassets', r'no-site-artefacts', r'keep-original-xml'):
        if options[name.replace(r'-', r'_')]:
            command.append(rf'--{name}')
    for name in (r'ppinclude', r'ppexclude', r'theme', r'threads'):
        value = options[name]
        if value is not None:
            command.append(rf'--{name}={value}')
    command.append(str((config or args.config).absolute()))
    return command


def start_worker(command: list, **options) -> subprocess.Popen:
    """Starts a poxy process with its output captured as text. The options are those of subprocess.Popen."""
    return subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding='utf-8',
        errors='replace',
        # python uses the code page for a redirected stdout on windows
        env={**os.environ, r'PYTHONIOENCODING': r'utf-8'},
        **options,
    )


__all__ = ['start_worker', 'worker_command']
