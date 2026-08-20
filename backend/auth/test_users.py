"""In-code credentials map for the 10 test accounts (user1..user10).

Why this lives here and not in the database:
    The client will replace this with real SSO. Keeping credentials in code
    means the migration to SSO is a single delete — no schema rollback, no
    leftover password column, no plaintext rows in the users table.

When SSO ships:
    1. Delete this file.
    2. Replace `lookup` calls in routers/auth.py with the SSO callback flow.
    3. The `users` table is unchanged — sso_subject_id already exists for
       this exact purpose.

Mapping:

    username (also stored as users.sso_subject_id) → (user_id UUID, password)

The user_id values match the rows seeded by
    scripts/migrations/2026-04-22_seed_test_users.sql
so login can issue a JWT whose `sub` claim resolves to a real users row.
"""

from __future__ import annotations

from typing import NamedTuple


class TestUser(NamedTuple):
    user_id: str
    password: str


# Each password ends in the user number so QA can tell at a glance which
# account they're logged into. Not secrets — these accounts only exist for
# isolation testing.
TEST_USERS: dict[str, TestUser] = {
    "user1":  TestUser("a0000000-0000-0000-0000-000000000010", "Password1!"),
    "user2":  TestUser("a0000000-0000-0000-0000-000000000011", "Password2!"),
    "user3":  TestUser("a0000000-0000-0000-0000-000000000012", "Password3!"),
    "user4":  TestUser("a0000000-0000-0000-0000-000000000013", "Password4!"),
    "user5":  TestUser("a0000000-0000-0000-0000-000000000014", "Password5!"),
    "user6":  TestUser("a0000000-0000-0000-0000-000000000015", "Password6!"),
    "user7":  TestUser("a0000000-0000-0000-0000-000000000016", "Password7!"),
    "user8":  TestUser("a0000000-0000-0000-0000-000000000017", "Password8!"),
    "user9":  TestUser("a0000000-0000-0000-0000-000000000018", "Password9!"),
    "user10": TestUser("a0000000-0000-0000-0000-000000000019", "Password10!"),
}


def verify(username: str, password: str) -> TestUser | None:
    """Return the TestUser if (username, password) match, else None.

    Lookup is case-insensitive on username; password comparison is exact.
    """
    record = TEST_USERS.get(username.strip().lower())
    if record is None:
        return None
    if record.password != password:
        return None
    return record
