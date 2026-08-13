"""Shared Oracle connection pool (python-oracledb thin mode)."""

from __future__ import annotations

import array
import os
import sys
from typing import Any, AsyncGenerator

import oracledb

# Module-level pool — populated by init_pool() at startup
db_pool: oracledb.AsyncConnectionPool | None = None


async def init_pool() -> None:
    """Create the oracledb async connection pool from environment variables. Call once at startup."""
    global db_pool
    # Return CLOB/BLOB as Python str/bytes directly instead of LOB objects
    oracledb.defaults.fetch_lobs = False
    user = os.environ.get("ORACLE_USER", "")
    password = os.environ.get("ORACLE_PASSWORD", "")
    dsn = os.environ.get("ORACLE_DSN", "")
    wallet_dir = os.environ.get("ORACLE_WALLET_DIR", "") or None
    wallet_password = os.environ.get("ORACLE_WALLET_PASSWORD", "") or None

    if not dsn or not user:
        print("ERROR [db.pool]: ORACLE_DSN or ORACLE_USER is not set in .env", file=sys.stderr)
        return

    print(f"INFO  [db.pool]: Connecting to Oracle DSN={dsn} user={user}", file=sys.stderr)
    try:
        db_pool = oracledb.create_pool_async(
            user=user,
            password=password,
            dsn=dsn,
            min=2,
            max=10,
            increment=1,
            config_dir=wallet_dir,
            wallet_location=wallet_dir,
            wallet_password=wallet_password,
        )
        print("INFO  [db.pool]: Oracle pool created successfully", file=sys.stderr)
    except Exception as exc:
        print(f"ERROR [db.pool]: Failed to connect — {exc}", file=sys.stderr)


async def close_pool() -> None:
    """Close the oracledb pool gracefully. Call once at shutdown."""
    global db_pool
    if db_pool:
        await db_pool.close()
        db_pool = None


async def get_db() -> AsyncGenerator[oracledb.AsyncConnection, None]:
    """FastAPI dependency for **single-statement / autocommit** workloads.

    Each query is its own transaction — fine for simple CRUD. If your handler
    issues several writes that must succeed or fail together (e.g. insert
    parent + insert children, or insert + update referencing it), use
    :func:`get_db_tx` instead. Mixing autocommit with multi-step writes
    silently produces partial commits.
    """
    from fastapi import HTTPException, status
    if db_pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not available. Check Oracle credentials and restart the server.",
        )
    async with db_pool.acquire() as conn:
        conn.autocommit = True
        yield conn


async def get_db_tx() -> AsyncGenerator[oracledb.AsyncConnection, None]:
    """FastAPI dependency for **multi-statement transactional** workloads.

    autocommit is disabled. The dependency commits on a clean exit and
    rolls back if the handler raises, so a sequence of writes is atomic.
    Prefer this for anything that mutates more than one row across more
    than one statement.

    Example::

        @router.post("/foo")
        async def create_foo(body, conn=Depends(get_db_tx)):
            await execute(conn, "INSERT INTO a ...", {...})
            await execute(conn, "UPDATE b ...",     {...})
            # commits automatically when the handler returns;
            # rolls back automatically if either statement raises.
    """
    from fastapi import HTTPException, status
    if db_pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not available. Check Oracle credentials and restart the server.",
        )
    async with db_pool.acquire() as conn:
        conn.autocommit = False
        try:
            yield conn
        except Exception:
            try:
                await conn.rollback()
            except Exception:  # noqa: BLE001 — best-effort cleanup on a broken conn
                pass
            raise
        else:
            await conn.commit()


# ─── Query helpers ────────────────────────────────────────────────────────────
# These mirror the asyncpg conn.fetch / conn.fetchrow / conn.execute API so
# service modules only need to change SQL syntax, not call patterns.

async def fetchall(conn: oracledb.AsyncConnection, sql: str, params: Any = None) -> list[dict[str, Any]]:
    """Execute a SELECT and return all rows as a list of lowercase-keyed dicts."""
    cursor = conn.cursor()
    if params is not None:
        await cursor.execute(sql, params)
    else:
        await cursor.execute(sql)
    if cursor.description is None:
        return []
    cols = [col[0].lower() for col in cursor.description]
    rows = await cursor.fetchall()
    return [{col: val for col, val in zip(cols, row)} for row in rows]


async def fetchone(conn: oracledb.AsyncConnection, sql: str, params: Any = None) -> dict[str, Any] | None:
    """Execute a SELECT and return the first row as a dict, or None if no rows."""
    cursor = conn.cursor()
    if params is not None:
        await cursor.execute(sql, params)
    else:
        await cursor.execute(sql)
    if cursor.description is None:
        return None
    row = await cursor.fetchone()
    if row is None:
        return None
    cols = [col[0].lower() for col in cursor.description]
    return {col: val for col, val in zip(cols, row)}


async def execute(conn: oracledb.AsyncConnection, sql: str, params: Any = None) -> int:
    """Execute a DML statement and return the number of rows affected."""
    cursor = conn.cursor()
    if params is not None:
        await cursor.execute(sql, params)
    else:
        await cursor.execute(sql)
    return cursor.rowcount


async def executemany(conn: oracledb.AsyncConnection, sql: str, params_list: list) -> int:
    """Execute a DML statement for each item in params_list. Returns total rowcount."""
    cursor = conn.cursor()
    await cursor.executemany(sql, params_list)
    return cursor.rowcount


def to_vector(embedding: list[float]) -> array.array:
    """Convert a Python float list to an oracledb-compatible FLOAT32 vector."""
    return array.array('f', embedding)
