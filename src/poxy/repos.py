#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Functions and classes for working with various source control repositories.
"""

import typing
from urllib.parse import quote

from .utils import *

# =======================================================================================================================
# base class
# =======================================================================================================================


class Repository:
    KEY = r''
    HOST_URI = r''
    PAGES_PATH = r''  # the part of the URI between the repository and pages like 'issues'
    HAS_SUBGROUPS = False

    def __init__(self, user_and_repo: str):
        names = [name.strip() for name in re.split(r'[/\\:,;|]', user_and_repo)]
        is_valid = len(names) == 2 or (len(names) > 2 and self.HAS_SUBGROUPS)
        if not is_valid or not all(re.fullmatch(r'[a-zA-Z0-9_+.-]+', name) for name in names):
            raise Error(rf'could not extract user-repository pair from "{user_and_repo}"')
        self.user, self.repository = r'/'.join(names[:-1]), names[-1]
        self.uri = rf'{self.HOST_URI}/{self.user}/{self.repository}'
        self.issues_uri = rf'{self.uri}{self.PAGES_PATH}/issues'
        self.releases_uri = rf'{self.uri}{self.PAGES_PATH}/releases'
        self.release_badge_uri: typing.Optional[str] = None
        self.icon_filename = rf'poxy-icon-{self.KEY}.svg'

    def __bool__(self) -> bool:
        return True

    def __str__(self) -> str:
        return rf'{self.user}/{self.repository}'

    def make_user_uri(self, username) -> str:
        assert username is not None
        return rf'{self.HOST_URI}/{str(username).strip()}'

    def make_issue_uri(self, key) -> str:
        assert key is not None
        return rf'{self.issues_uri}/{str(key).strip()}'

    def make_pull_request_uri(self, key) -> str:
        raise NotImplementedError

    def make_file_uri(self, path: Path, is_dir: bool) -> str:
        """The page for a path that is relative to the root of the repository, on the default branch."""
        return rf'{self.uri}{self.PAGES_PATH}/{"tree" if is_dir else "blob"}/HEAD/{quote(path.as_posix())}'


# =======================================================================================================================
# GitHub
# =======================================================================================================================


class GitHub(Repository):
    KEY = r'github'
    HOST_URI = r'https://github.com'

    def __init__(self, user_and_repo: str):
        super().__init__(user_and_repo)
        self.release_badge_uri = (
            rf'https://img.shields.io/github/v/release/{self.user}/{self.repository}?style=flat-square'
        )

    def make_pull_request_uri(self, key) -> str:
        assert key is not None
        return rf'{self.uri}/pull/{str(key).strip()}'


# =======================================================================================================================
# GitLab
# =======================================================================================================================


class GitLab(Repository):
    KEY = r'gitlab'
    HOST_URI = r'https://gitlab.com'
    PAGES_PATH = r'/-'
    HAS_SUBGROUPS = True

    def make_pull_request_uri(self, key) -> str:
        assert key is not None
        return rf'{self.uri}{self.PAGES_PATH}/merge_requests/{str(key).strip()}'


# =======================================================================================================================
# all repo types
# =======================================================================================================================

TYPES = (GitHub, GitLab)
KEYS = tuple([t.KEY for t in TYPES])

__all__ = ['GitHub', 'GitLab', 'TYPES', 'KEYS']
