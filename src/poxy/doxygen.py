#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Functions and classes for working with Doxygen.
"""

import os
import re
import shutil
import subprocess

from .utils import *

# =======================================================================================================================
# functions
# =======================================================================================================================


def mangle_name(name):
    '''
    A lightweight version of doxygen's escapeCharsInString()
    (see https://github.com/doxygen/doxygen/blob/master/src/util.cpp)
    '''
    assert name is not None
    name = name.replace('_', '__')
    name = name.replace(':', '_1')
    name = name.replace('/', '_2')
    name = name.replace('<', '_3')
    name = name.replace('>', '_4')
    name = name.replace('*', '_5')
    name = name.replace('&', '_6')
    name = name.replace('|', '_7')
    name = name.replace('.', '_8')
    name = name.replace('!', '_9')
    name = name.replace(',', '_00')
    name = name.replace(' ', '_01')
    name = name.replace('{', '_02')
    name = name.replace('}', '_03')
    name = name.replace('?', '_04')
    name = name.replace('^', '_05')
    name = name.replace('%', '_06')
    name = name.replace('(', '_07')
    name = name.replace(')', '_08')
    name = name.replace('+', '_09')
    name = name.replace('=', '_0a')
    name = name.replace('$', '_0b')
    name = name.replace('\\', '_0c')
    name = name.replace('@', '_0d')
    name = name.replace(']', '_0e')
    name = name.replace('[', '_0f')
    name = name.replace('#', '_0g')
    name = re.sub(r'[A-Z]', lambda m: '_' + m[0].lower(), name)
    return name


def format_for_doxyfile(val):
    if val is None:
        return ''
    elif isinstance(val, str):
        return '"' + val.replace('"', '\\"') + '"'
    elif isinstance(val, Path):
        return format_for_doxyfile(str(val))
    elif isinstance(val, bool):
        return r'YES' if val else r'NO'
    elif isinstance(val, (int, float)):
        return str(val)
    else:
        raise AssertionError


def path() -> Path:
    if not hasattr(path, "val"):

        def test_path(p):
            if not p:
                return None
            p = Path(p)
            if not p.exists() or not p.is_file() or not os.access(str(p), os.X_OK):
                return None
            return p.resolve()

        doxygen = None
        for name in (r'doxygen.exe', r'doxygen'):
            doxygen = test_path(shutil.which(name))
            if doxygen is not None:
                break

        if doxygen is None:
            for p in (
                'C:\\Program Files\\doxygen\\bin\\doxygen.exe',  #
                'C:\\Program Files (x86)\\doxygen\\bin\\doxygen.exe',
                r'/usr/local/bin/doxygen',
            ):
                try:
                    doxygen = test_path(p)
                    if doxygen is not None:
                        break
                except Exception:
                    pass

        if doxygen is None:
            raise Error(rf'Could not find Doxygen on system path')

        path.val = doxygen
    return path.val


def raw_version_string() -> str:
    if not hasattr(raw_version_string, "val"):
        proc = subprocess.run([str(path()), r'--version'], capture_output=True, encoding=r'utf-8', check=True)
        val = proc.stdout.strip() if proc.stdout is not None else ''
        if not val and proc.stderr.strip():
            raise Error(rf'doxygen exited with error: {proc.stderr.strip()}')
        raw_version_string.val = val
    return raw_version_string.val


def version() -> tuple[int, int, int]:
    if not hasattr(version, "val"):
        val = raw_version_string()
        val = re.fullmatch(r'^\s*v?\s*([0-9]+)\s*[.]\s*([0-9]+)\s*[.]\s*([0-9]+)(?:[^0-9].*)?$', val, flags=re.I)
        assert val
        version.val = int(val[1]), int(val[2]), int(val[3])
    return version.val


def version_string() -> str:
    return rf'{version()[0]}.{version()[1]}.{version()[2]}'


# =======================================================================================================================
# version policy + capabilities
# =======================================================================================================================
#
# poxy is a man-in-the-middle between doxygen and m.css, so it has to know which doxygen versions it can
# normalise correctly. the constants below mirror the version matrix exercised by the convergence CI.
# version-reactive behaviour is expressed as named capability predicates rather than bare version tuples
# scattered through the pipeline, so the "what changed in which version" knowledge lives in one place.

# oldest doxygen poxy supports; below this the XML shape the fixups expect is not guaranteed
MINIMUM_VERSION = (1, 9, 3)

# version the convergence golden is blessed against (poxy --update-tests / pytest --regenerate)
REFERENCE_VERSION = (1, 14, 0)

# newest doxygen exercised by CI; newer may work but is unverified, so it only warns
HIGHEST_TESTED_VERSION = (1, 18, 0)

# releases inside that range which poxy does not normalise for and CI does not exercise. 1.9.7 discards
# a markdown page's '{#id}' label outright (the page keeps its md_* name and nothing can @ref it), on top
# of the concept <includes> and member-reference regressions poxy already works around
UNSUPPORTED_VERSIONS = {(1, 9, 7)}


def _format_version(v) -> str:
    return r'.'.join(str(i) for i in v)


def check_supported(context=None):
    '''
    Enforces poxy's doxygen version-support policy: a hard error below MINIMUM_VERSION, a warning above
    HIGHEST_TESTED_VERSION or on one of the UNSUPPORTED_VERSIONS. Call once before relying on doxygen's
    output.
    '''
    v = version()
    if v < MINIMUM_VERSION:
        raise Error(
            rf'doxygen {version_string()} is too old; poxy needs at least {_format_version(MINIMUM_VERSION)} '
            rf'(recommended: {_format_version(REFERENCE_VERSION)}). please upgrade doxygen.'
        )
    if v in UNSUPPORTED_VERSIONS and context is not None:
        context.warning(
            rf'doxygen {version_string()} is not supported; it has known defects poxy does not work around '
            rf'(recommended: {_format_version(REFERENCE_VERSION)}). please upgrade doxygen.'
        )
    if v > HIGHEST_TESTED_VERSION and context is not None:
        context.warning(
            rf'doxygen {version_string()} is newer than the most recent version poxy has been tested against '
            rf'({_format_version(HIGHEST_TESTED_VERSION)}); output may contain un-normalised quirks'
        )


def has_unresolved_member_references() -> bool:
    '''
    doxygen >= 1.9.7 emits member references that m.css cannot resolve on its own, so poxy resolves
    them itself during xml preprocessing. see https://github.com/mosra/m.css/issues/239
    '''
    return version() >= (1, 9, 7)


def duplicates_markdown_anchor_link_text() -> bool:
    '''
    doxygen 1.17.x repeats the label of a markdown in-page anchor link ('[text](#anchor)') as plain
    text directly after the <ref> it generates for it, so the label renders twice.
    '''
    return (1, 17, 0) <= version() < (1, 18, 0)


# =======================================================================================================================
# Doxyfile
# =======================================================================================================================


class Doxyfile:
    def __init__(self, input_path=None, output_path=None, cwd=None, logger=None, flush_at_exit=True):
        self.__logger = logger
        self.__dirty = True
        self.__text = ''
        self.__autoflush = bool(flush_at_exit)
        self.__cwd = Path.cwd() if cwd is None else coerce_path(cwd).resolve()
        assert_existing_directory(self.__cwd)

        # the input + output
        self.__input_path = input_path
        if self.__input_path is not None:
            self.__input_path = coerce_path(self.__input_path)
        self.__output_path = output_path
        if self.__output_path is not None:
            self.__output_path = coerce_path(self.__output_path)

        # read in doxyfile
        if self.__input_path is not None:
            if not self.__input_path.is_file():
                raise Error(rf'{self.__input_path} was not a file')
            self.__text = read_all_text_from_file(self.__input_path, logger=self.__logger).strip()
            self.cleanup()  # expands includes

        # ...or generate one
        else:
            result = subprocess.run(
                [str(path()), r'-s', r'-g', r'-'], check=True, capture_output=True, cwd=self.__cwd, encoding='utf-8'
            )
            self.__text = result.stdout.strip()

        # simplify regex searches by ensuring there's always leading and trailing newlines
        self.__text = f'\n{self.__text}\n'

    def cleanup(self):
        if not self.__dirty:
            return
        if 1:
            log(self.__logger, rf'Cleaning doxyfile')
            # https://github.com/marzer/poxy/issues/33:
            self.__text = re.sub(r'_ENCODING\s*=\s*"([^"]*?)"', r'_ENCODING = \1', self.__text)
            result = subprocess.run(
                [str(path()), r'-s', r'-u', r'-'],
                check=True,
                capture_output=True,
                cwd=self.__cwd,
                encoding=r'utf-8',
                input=self.__text,
            )
            self.__text = result.stdout.strip()
        self.__dirty = False

    def flush(self):
        self.cleanup()
        if self.__output_path is not None:
            write_text(self.__output_path, self.__text, logger=self.__logger)

    def hash(self):
        return sha1(self.__text)

    def contains(self, text):
        assert text is not None
        return self.__text.find(text) != -1

    def get_value(self, key, fallback=None):
        # doxygen allows values to appear multiple times and only accepts the last one
        values = re.findall(rf'^[ \t]*{key}[ \t]*=(.*)$', self.__text, flags=re.M)
        return (values[-1].strip(' "') if values else '') or fallback

    def get_boolean(self, key, fallback=False):
        val = self.get_value(key)
        if val is None:
            return fallback
        return val.upper() == 'YES'

    def append(self, *args, end='\n', sep=' '):
        self.__text = rf'{self.__text}{sep.join(args)}{end}'
        self.__dirty = True
        return self

    def add_value(self, key, value=None):
        if value is not None:
            if isinstance(value, (list, tuple, set)):
                if value:
                    for v in value:
                        if v is not None:
                            self.append(rf'{key:<23}+= {format_for_doxyfile(v)}')
            else:
                self.append(rf'{key:<23}+= {format_for_doxyfile(value)}')
            self.__dirty = True
        return self

    def set_value(self, key, value=None):
        if value is not None and isinstance(value, (list, tuple, set)):
            if not value:
                self.append(rf'{key:<23}=')
            else:
                first = True
                for v in value:
                    if first:
                        self.append(rf'{key:<23}=  {format_for_doxyfile(v)}')
                    else:
                        self.add_value(key, v)
                    first = False
        else:
            self.append(rf'{key:<23}=  {format_for_doxyfile(value)}')
        self.__dirty = True
        return self

    def get_text(self):
        return self.__text

    def __enter__(self):
        return self

    def __exit__(self, type, value, traceback):
        if traceback is None and self.__autoflush:
            self.flush()
