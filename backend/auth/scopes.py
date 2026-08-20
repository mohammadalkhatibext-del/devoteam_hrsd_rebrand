"""Canonical names for the CEO role and the CEO document scope.

The product calls this concept "CEO". The deployed system stores it as
"minister", a leftover from before the rebrand: it is the role string inside
already-issued JWTs, the value in the ``scope`` column of every existing row,
and a path segment in object storage (BUG-C11).

This module is the **expand** half of an expand/contract rename, chosen because
the app is already live:

  * **Input accepts both.** A JWT minted before or after this change works, so a
    rolling deploy — and every token already in circulation — keeps working.
  * **Storage never changes.** ``STORED_CEO_SCOPE`` is still "minister", so no
    data migration is required and an older instance running alongside a newer
    one reads exactly what it expects.
  * **Output stays compatible.** Callers keep receiving "minister"; anything new
    is additive.

The contract half — switching the stored value and dropping the alias — needs a
data migration plus an object-storage move, and must not happen until every
deployed instance understands both names. Until then, treat "minister" as the
value on the wire and ``CEO_*`` as the name in code.
"""

from __future__ import annotations

# What the product calls it, and what new code should read.
CEO_ROLE = "ceo"
CEO_SCOPE = "ceo"

# What is actually written to the database and embedded in existing JWTs.
# Changing this constant is the entire contract-phase migration.
STORED_CEO_ROLE = "minister"
STORED_CEO_SCOPE = "minister"

# Every spelling accepted on input.
_CEO_ALIASES = frozenset({CEO_ROLE, STORED_CEO_ROLE})


def is_ceo(role: str | None) -> bool:
    """True when the caller holds the CEO role under either spelling."""
    return str(role or "").strip().lower() in _CEO_ALIASES


def is_ceo_scope(scope: str | None) -> bool:
    """True when the value names the CEO document scope under either spelling."""
    return str(scope or "").strip().lower() in _CEO_ALIASES


def to_stored_scope(scope: str | None) -> str:
    """Map a caller-supplied scope onto the value used in the database.

    "ceo" and "minister" both become the stored "minister"; anything else is
    passed through untouched so "public" and "private" are unaffected.
    """
    text = str(scope or "").strip().lower()
    return STORED_CEO_SCOPE if text in _CEO_ALIASES else text
