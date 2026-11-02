"""A stand-in for the one rule of Postgres's parser that refused ``right``, kept apart from the
translator it judges.

There is no Postgres in the test suite, and the fake the mirror tests use ignores every
``CREATE`` (the tables "already exist", which is the live Supabase's position). That is why
``PRIMARY KEY (market_date, signal, right)`` reached production unnoticed: nothing ran the
translated DDL through anything that could object to a reserved word.

The rule, from the PostgreSQL manual (appendix "SQL Key Words", the categories "reserved" and
"reserved (can be function or type)"): such a word cannot be a column name unless it is quoted.
The list is written out here and is NOT imported from ``tbot``, so a wrong list in the
translator cannot make this check blind in the same way. It was written from the manual and
checked against nothing but the keyword table that ships with Pygments (``SYSTEM_USER``,
added in PostgreSQL 16, is not in that table). It was NOT checked against a live server.
"""
from __future__ import annotations

import re

PG_RESERVED = frozenset({
    "all", "analyse", "analyze", "and", "any", "array", "as", "asc", "asymmetric", "both", "case",
    "cast", "check", "collate", "column", "constraint", "create", "current_catalog", "current_date",
    "current_role", "current_time", "current_timestamp", "current_user", "default", "deferrable",
    "desc", "distinct", "do", "else", "end", "except", "false", "fetch", "for", "foreign", "from",
    "grant", "group", "having", "in", "initially", "intersect", "into", "lateral", "leading",
    "limit", "localtime", "localtimestamp", "not", "null", "offset", "on", "only", "or", "order",
    "placing", "primary", "references", "returning", "select", "session_user", "some", "symmetric",
    "system_user", "table", "then", "to", "trailing", "true", "union", "unique", "user", "using",
    "variadic", "when", "where", "window", "with", "authorization", "binary", "collation",
    "concurrently", "cross", "current_schema", "freeze", "full", "ilike", "inner", "is", "isnull",
    "join", "left", "like", "natural", "notnull", "outer", "overlaps", "right", "similar",
    "tablesample", "verbose",
})

DDL_VOCABULARY = frozenset({
    "and", "check", "create", "default", "foreign", "in", "is", "not", "null", "on", "primary",
    "references", "table", "unique", "where",
})
"""The reserved words the schema's own statements use as KEYWORDS. Measured on the real schema
(``schema.sql`` through ``to_postgres_schema``): AND, CHECK, CREATE, DEFAULT, FOREIGN, IN, IS,
NOT, NULL, ON, PRIMARY, REFERENCES, TABLE, UNIQUE, WHERE. A bare reserved word outside this set
is an identifier that Postgres will refuse. A new keyword in a new statement fails the check
once, on purpose: add it here after reading the statement."""

_SKIP = re.compile(r"""--[^\n]*|'(?:[^']|'')*'|"(?:[^"]|"")*\"""")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")


def bare_reserved_words(statement: str) -> list[str]:
    """Reserved words in ``statement`` that are neither quoted, nor inside a string or a
    comment, nor part of the DDL vocabulary: the identifiers Postgres would refuse."""
    code = _SKIP.sub(" ", statement)
    return [w.lower() for w in _WORD.findall(code)
            if w.lower() in PG_RESERVED and w.lower() not in DDL_VOCABULARY]


def syntax_error_for(statement: str) -> str | None:
    """The message Postgres gave in the live log, or ``None`` when the statement is fine."""
    bare = bare_reserved_words(statement)
    return f'syntax error at or near "{bare[0]}"' if bare else None
