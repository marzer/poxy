#!/usr/bin/env python3
# This file is a part of marzer/poxy and is subject to the terms of the MIT license.
# Copyright (c) Mark Gillard <mark.gillard@outlook.com.au>
# See https://github.com/marzer/poxy/blob/main/LICENSE.txt for the full license text.
# SPDX-License-Identifier: MIT

import datetime
import re

from schema import And, Optional, Or, Schema, SchemaError, Use

py2toml = {
    str: r'string',
    list: r'array',
    dict: r'table',
    int: r'integer',
    float: r'float',
    bool: r'boolean',
    datetime.date: r'date',
    datetime.time: r'time',
    datetime.datetime: r'date-time',
}


def ValueOrArray(typ, name='', length=None):
    inner = None
    # schema's And/Or/Use accept heterogeneous args by design but their type hints model this poorly
    if length is None:
        inner = Or(
            typ,
            [typ],  # pyright: ignore[reportArgumentType]
            error=rf'{name + ": " if name else ""}expected {py2toml[typ]} or array of {py2toml[typ]}s',
        )
    else:
        err = rf'{name + ": " if name else ""}expected {py2toml[typ]} or array of {length} {py2toml[typ]}{"s" if length != 1 else ""}'
        inner = And(
            Or(typ, [typ], error=err),  # pyright: ignore[reportArgumentType]
            lambda v: not isinstance(v, list) or len(v) == length,
            error=err,
        )
    return And(inner, Use(lambda x: x if isinstance(x, list) else [x]))  # pyright: ignore[reportArgumentType]


def Stripped(typ, allow_empty=True, name=''):
    # schema's And/Or/Use accept heterogeneous args by design but their type hints model this poorly
    return And(
        And(
            typ,
            Use(lambda x: x.strip()),  # pyright: ignore[reportArgumentType]
            error=rf'{name + ": " if name else ""}expected {py2toml[typ]}',
        ),
        And(  # pyright: ignore[reportArgumentType]
            lambda x: allow_empty or len(x) > 0, error=rf'{name or "value"} cannot be blank'
        ),
    )


def OneOf(*options):
    """Accepts a value that has one of some types, or that is equal to one of some values."""
    names = [py2toml[o] if isinstance(o, type) else repr(o) for o in options]
    return Or(*options, error=rf'expected {", ".join(names[:-1])} or {names[-1]}')


def validate_config(schema: Schema, config: dict) -> dict:
    """Validates a config. The error has the full name of the option."""
    try:
        return schema.validate(config)
    except SchemaError as err:
        option = '.'.join(re.findall(r"^Key '(.+)' error:$", '\n'.join(map(str, err.autos)), flags=re.M))
        message = [m for m in (*err.autos, *err.errors) if m][-1]
        raise SchemaError(rf'{option}: {message}') from None


__all__ = [
    'And',
    'Optional',
    'Or',
    'Schema',
    'Use',
    'ValueOrArray',
    'Stripped',
    'OneOf',
    'validate_config',
    'SchemaError',
]
