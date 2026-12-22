#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Low-level helper functions and useful bits.
"""

import contextlib
import errno
import io
import logging
import os
import re
import subprocess
import sys
import time
import typing  # noqa: F401  (re-exported transitively via 'from .utils import *')
from pathlib import Path  # noqa: F401  (re-exported transitively via 'from .utils import *')

import requests
from misk import *

from . import paths  # noqa: F401  (re-exported transitively via 'from .utils import *')

# =======================================================================================================================
# FUNCTIONS
# =======================================================================================================================


def regex_trie(*words: str) -> str:
    """Returns an expression that matches any of the words, and never backtracks over their common prefixes."""
    assert words
    trie = {}
    for word in words:
        assert word
        node = trie
        for char in word:
            node = node.setdefault(char, {})
        node[None] = {}  # end of a word

    def to_regex(node: dict) -> str:
        branches = [re.escape(char) + to_regex(child) for char, child in node.items() if char is not None]
        branches.sort(key=lambda b: (-len(b), b))
        if not branches:
            return r''
        if len(branches) > 1:
            is_char_class = all(len(b) == 1 for b in branches)
            pattern = rf'[{"".join(branches)}]' if is_char_class else rf'(?:{"|".join(branches)})'
        elif None not in node:
            return branches[0]
        else:
            pattern = branches[0] if len(branches[0]) == 1 else rf'(?:{branches[0]})'
        return rf'{pattern}?' if None in node else pattern

    return to_regex(trie)


def regex_or(patterns, pattern_prefix='', pattern_suffix='', flags=0):
    patterns = [str(r) for r in patterns if r is not None and r]
    patterns.sort()
    pattern = ''
    if patterns:
        pattern = '(?:(?:' + ')|(?:'.join(patterns) + '))'
    patterns = re.compile(rf'{pattern_prefix}{pattern}{pattern_suffix}', flags=flags)
    return patterns


def compile_user_regex(option: str, pattern: str, embedded=False) -> re.Pattern:
    """Compiles a regular expression from the user, or raises an Error that names the option it came from.

    embedded: the pattern is going to be part of a larger one, which has stricter rules (e.g. '(?i)x').
    """
    try:
        compiled = re.compile(pattern)
        if embedded:
            re.compile(rf'(?:{pattern})')
        return compiled
    except re.error as exc:
        raise Error(rf"{option}: '{pattern}' is not a valid regular expression: {exc}") from exc


def log(logger, msg, level=logging.INFO):
    if logger is None or msg is None:
        return
    if isinstance(logger, bool):
        if logger:
            print(msg, file=sys.stderr if level >= logging.WARNING else sys.stdout, flush=True)
    elif isinstance(logger, logging.Logger):
        logger.log(level, msg)
    elif isinstance(logger, io.IOBase):
        print(msg, file=logger)
    else:
        logger(msg)


def write_text(path, text: str, logger=None):
    """Writes a utf-8 text file with unix line endings."""
    log(logger, rf'Writing {path}')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def _try_lock(file) -> bool:
    try:
        if sys.platform == 'win32':
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as err:
        if err.errno in (errno.EACCES, errno.EAGAIN):
            return False
        raise
    return True


def _unlock(file):
    if sys.platform == 'win32':
        import msvcrt

        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_UN)


@contextlib.contextmanager
def interprocess_lock(path, timeout: float):
    """Waits until no other process has the lock file locked, then locks it.

    Continues without the lock after the timeout (in seconds), or if the file system does not support locks.
    The lock of a process that dies is released.
    """
    with open(path, 'ab') as file:
        deadline = time.monotonic() + timeout
        locked = False
        with contextlib.suppress(OSError):
            locked = _try_lock(file)
            while not locked and time.monotonic() < deadline:
                time.sleep(0.05)
                locked = _try_lock(file)
        try:
            yield
        finally:
            if locked:
                _unlock(file)


def combine_dicts(x, y):
    z = x.copy()
    z.update(y)
    return z


RX_IS_URI = re.compile(r'^[a-zA-Z][a-zA-Z0-9_]*://.+$')


def is_uri(s):
    global RX_IS_URI
    return RX_IS_URI.fullmatch(str(s)) is not None


def path_exists(path) -> bool:
    """Path.exists() that tolerates an over-long path component. Doxygen derives XML filenames from
    compound ids, and a deeply-nested template instantiation can produce an id longer than the filesystem's
    per-component limit (typically 255 bytes); stat() then raises OSError [Errno 36] ENAMETOOLONG. Such a
    file cannot exist (Doxygen couldn't have written it either), so treat it as absent rather than crashing
    (marzer/poxy#21)."""
    try:
        return Path(path).exists()
    except OSError:
        return False


def filter_filenames(files, include, exclude):
    if include is not None:
        files = [f for f in files if include.search(f.name)]
    if exclude is not None:
        files = [f for f in files if not exclude.search(f.name)]
    return files


DOWNLOAD_HEADERS = {r'User-Agent': r'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:104.0) Gecko/20100101 Firefox/104.0'}


def download_text(uri: str, timeout=10, encoding='utf-8') -> str:
    assert uri is not None
    global DOWNLOAD_HEADERS
    response = requests.get(str(uri), headers=DOWNLOAD_HEADERS, timeout=timeout, stream=False, allow_redirects=True)
    response.raise_for_status()
    if encoding is not None:
        response.encoding = encoding
    return response.text


def download_binary(uri: str, timeout=10) -> bytes:
    assert uri is not None
    global DOWNLOAD_HEADERS
    response = requests.get(str(uri), headers=DOWNLOAD_HEADERS, timeout=timeout, stream=False, allow_redirects=True)
    response.raise_for_status()
    return response.content


# github:// sources let a tagfile be fetched from a private repo's gh-pages branch via the authenticated API
# (private GitHub Pages can't be fetched directly - they redirect to a browser-only OAuth flow).
GITHUB_TAGFILE_URI = re.compile(r'^github://(?P<owner>[^/]+)/(?P<repo>[^/]+)/(?P<path>.+?)(?:@(?P<ref>[^@/]+))?$')


def is_github_uri(s) -> bool:
    return GITHUB_TAGFILE_URI.fullmatch(str(s)) is not None


def github_token() -> typing.Optional[str]:
    """Resolve a GitHub token from the environment (CI) or the gh CLI's stored credential (local)."""
    for var in (r'GH_TOKEN', r'GITHUB_TOKEN'):
        tok = os.environ.get(var)
        if tok and tok.strip():
            return tok.strip()
    try:
        result = subprocess.run([r'gh', r'auth', r'token'], capture_output=True, text=True, timeout=10)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def github_api_get(url: str, token: typing.Optional[str], accept=r'application/vnd.github+json', timeout=30):
    headers = {r'Accept': accept, r'X-GitHub-Api-Version': r'2022-11-28'}
    if token:
        headers[r'Authorization'] = rf'Bearer {token}'
    response = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    response.raise_for_status()
    return response


def tail(s: str, split: str) -> str:
    assert s is not None
    assert split is not None
    assert split
    idx = s.rfind(split)
    if idx == -1:
        return s
    return s[idx + len(split) :]


def remove_duplicates(vals: list) -> list:
    new_vals = []
    for v in coerce_collection(vals):
        if v not in new_vals:
            new_vals.append(v)
    return new_vals


def temp_dir_name_for(input) -> str:
    """A directory name for a path: the end of the path for readability, and a hash because different paths
    can have the same readable part."""
    path = str(input).rstrip(r'\/')
    readable = re.sub(r'[^a-zA-Z0-9.]+', r'_', path)[-60:].strip(r'_.')
    return rf'{readable}_{sha1(path if paths.CASE_SENSITIVE else path.upper())[:8]}'


# =======================================================================================================================
# REGEX REPLACER
# =======================================================================================================================


class RegexReplacer:
    def __substitute(self, m):
        self.__result = True
        return self.__handler(m, self.__out_data)

    def __init__(self, regex, handler, value):
        self.__handler = handler
        self.__result = False
        self.__out_data = []
        self.__value = regex.sub(lambda m: self.__substitute(m), value)

    def __str__(self):
        return self.__value

    def __bool__(self):
        return self.__result

    def __len__(self):
        return len(self.__out_data)

    def __getitem__(self, index):
        return self.__out_data[index]


# =======================================================================================================================
# Custom exceptions
# =======================================================================================================================


class Error(Exception):
    """Base class for other exceptions."""

    def __init__(self, *message):
        self.__message = r' '.join([str(m) for m in message])
        super().__init__(self.__message)

    def __str__(self):
        return self.__message


class WarningTreatedAsError(Error):
    """Raised when a warning is generated and the user has chosen to treat warnings as errors."""

    pass


# =======================================================================================================================
# Defer (baby's first RAII)
# =======================================================================================================================


class Defer:
    def __init__(self, callable, *args, **kwargs):
        self.__callable = callable
        self.__args = args
        self.__kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, type, value, traceback):
        if self.__callable is not None:
            self.__callable(*self.__args, **self.__kwargs)
