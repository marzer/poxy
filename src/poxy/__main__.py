#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
The entry point for 'python -m poxy', and for the worker processes, which run this file by path.
"""

import sys
from pathlib import Path

if not __package__:
    # python adds the directory of a script to the import path, but the modules in this one are not top-level
    sys.path[0] = str(Path(__file__).resolve().parent.parent)

from poxy.main import main

if __name__ == '__main__':
    main()
