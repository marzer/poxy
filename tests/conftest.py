#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT

import sys
from pathlib import Path

import pytest

from poxy import doxygen

sys.path.insert(0, str(Path(__file__).parent))


def pytest_addoption(parser):
    parser.addoption(
        '--regenerate',
        action='store_true',
        default=False,
        help='bless the current poxy output as the expected snapshot instead of comparing against it',
    )


@pytest.fixture(scope='session')
def regenerate(request) -> bool:
    if not request.config.getoption('--regenerate'):
        return False
    if doxygen.version() != doxygen.REFERENCE_VERSION:
        reference = '.'.join(str(v) for v in doxygen.REFERENCE_VERSION)
        pytest.exit(f'--regenerate needs doxygen {reference}, found {doxygen.version_string()}', returncode=1)
    return True
