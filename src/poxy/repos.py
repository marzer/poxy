#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT
"""
Functions and classes for working with various source control repositories.
"""

import typing

from .utils import *

RX_REPO_PAIR = re.compile(r"""\s*([a-zA-Z0-9_+.-]+)\s*[/\\:,;|]\s*([a-zA-Z0-9_+.-]+)\s*""")


def extract_user_and_repo(s) -> tuple[str, str]:
    assert s is not None
    s = str(s)
    global RX_REPO_PAIR
    m = RX_REPO_PAIR.fullmatch(s)
    if not m:
        raise Error(rf'could not extract user-repository pair from "{s}"')
    return (m[1], m[2])


# =======================================================================================================================
# base class
# =======================================================================================================================


class Repository:
    KEY = r''
    HOST_URI = r''
    PAGES_PATH = r''  # the part of the URI between the repository and pages like 'issues'

    def __init__(self, user_and_repo: str):
        self.user, self.repository = extract_user_and_repo(user_and_repo)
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

    def make_pull_request_uri(self, key) -> str:
        assert key is not None
        return rf'{self.uri}/-/merge_requests/{str(key).strip()}'


# =======================================================================================================================
# all repo types
# =======================================================================================================================

TYPES = (GitHub, GitLab)
KEYS = tuple([t.KEY for t in TYPES])

__all__ = ['GitHub', 'GitLab', 'TYPES', 'KEYS']
