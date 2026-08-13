"""One-shot cleanup: remove orphan rows from knowledge_base_vectors.

An "orphan" row is one whose ``storage_path`` can no longer be served — typically
because the upload pipeline used to silently swallow OCI upload failures and
insert chunks with a bare object_name pointing to a file that was never actually
uploaded.

What gets flagged:
  - storage_path that does NOT start with 'oci://' (legacy bare object names)
  - storage_path 'oci://...' whose object is missing in the bucket (HEAD request)

Usage (run from project root, with .env loaded):
    python -m backend.scripts.cleanup_orphan_rag_chunks            # dry-run
    python -m backend.scripts.cleanup_orphan_rag_chunks --apply    # actually delete
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path


# ── Path / env bootstrap ──────────────────────────────────────────────────────
# Make backend/ importable and load .env from project root, mirroring main.py.

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv  # noqa: E402

_ENV_PATH = _BACKEND_DIR.parent / ".env"
load_dotenv(dotenv_path=_ENV_PATH, override=True)

from db import pool as db_pool_mod  # noqa: E402
from db.pool import fetchall, execute, init_pool, close_pool  # noqa: E402


def _oci_head_exists(storage_path: str) -> bool:
    """Return True iff the OCI object referenced by storage_path actually exists."""
    if not storage_path.startswith("oci://"):
        return False
    try:
        import oci as _oci
        config = _oci.config.from_file(os.environ.get("OCI_CONFIG_FILE", "~/.oci/config"))
        client = _oci.object_storage.ObjectStorageClient(config)
        namespace = os.environ["OCI_NAMESPACE"]
        bucket = os.environ["OCI_BUCKET_NAME"]
        # Strip 'oci://<bucket>/' prefix → object name
        object_name = storage_path.split("/", 3)[-1]
        client.head_object(namespace, bucket, object_name)
        return True
    except Exception:
        return False


async def _run(apply: bool) -> int:
    await init_pool()
    try:
        if db_pool_mod.db_pool is None:
            print("ERROR: DB pool not initialised — check ORACLE_* env vars in .env", file=sys.stderr)
            return 2

        async with db_pool_mod.db_pool.acquire() as conn:
            conn.autocommit = True

            rows = await fetchall(
                conn,
                """
                SELECT storage_path,
                       COUNT(*)               AS chunk_count,
                       MIN(original_filename) AS filename,
                       MIN(scope)             AS scope,
                       MIN(uploaded_by)       AS uploaded_by
                FROM knowledge_base_vectors
                GROUP BY storage_path
                """,
            )

            orphans = []
            healthy = 0
            for row in rows:
                sp = row["storage_path"]
                if not sp.startswith("oci://"):
                    # Legacy bare object_name from the era when OCI failures were swallowed.
                    orphans.append(row)
                    continue
                if _oci_head_exists(sp):
                    healthy += 1
                else:
                    orphans.append(row)

            print(f"Scanned {len(rows)} distinct storage_path(s):")
            print(f"  - {healthy} healthy oci:// objects")
            print(f"  - {len(orphans)} orphan(s) (bare path or missing in bucket)")
            print()

            if not orphans:
                print("Nothing to clean up.")
                return 0

            print("Orphan rows:")
            for o in orphans:
                print(
                    f"  - {o['filename']!r}  scope={o['scope']}  "
                    f"chunks={o['chunk_count']}  storage_path={o['storage_path']!r}"
                )

            if not apply:
                print("\nDry run — pass --apply to actually delete these chunks.")
                return 0

            deleted_total = 0
            for o in orphans:
                await execute(
                    conn,
                    "DELETE FROM knowledge_base_vectors WHERE storage_path = :sp",
                    {"sp": o["storage_path"]},
                )
                deleted_total += int(o["chunk_count"])
                print(f"Deleted {o['chunk_count']} chunks for {o['filename']!r}")

            print(f"\nDeleted {deleted_total} orphan chunks across {len(orphans)} document(s).")
            return 0
    finally:
        await close_pool()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete orphan chunks (default: dry-run, list only)",
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(_run(args.apply)))


if __name__ == "__main__":
    main()
