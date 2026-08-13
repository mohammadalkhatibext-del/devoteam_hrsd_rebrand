"""
Clears all document chunks from Oracle knowledge_base_vectors
and deletes all objects from OCI Object Storage bucket.

Run from project root:
  venv/Scripts/python scripts/cleanup_vectors_and_storage.py

Add --db-only or --oci-only to clear only one side.
"""

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")

import oracledb
import oci


def clear_oracle(dsn, user, password, wallet_dir, wallet_password):
    print("Connecting to Oracle...")
    conn = oracledb.connect(
        user=user,
        password=password,
        dsn=dsn,
        config_dir=wallet_dir,
        wallet_location=wallet_dir,
        wallet_password=wallet_password,
    )
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM knowledge_base_vectors")
    count = cur.fetchone()[0]
    print(f"  Found {count} rows in knowledge_base_vectors")
    cur.execute("TRUNCATE TABLE knowledge_base_vectors")
    conn.commit()
    print("  Truncated knowledge_base_vectors")

    # Also clear ingest_queue if it exists
    try:
        cur.execute("TRUNCATE TABLE ingest_queue")
        conn.commit()
        print("  Truncated ingest_queue")
    except oracledb.DatabaseError:
        pass  # table may not exist yet

    cur.close()
    conn.close()
    print("Oracle: done")


def clear_oci_bucket(config_file, namespace, bucket_name):
    print(f"Connecting to OCI bucket '{bucket_name}'...")
    config = oci.config.from_file(config_file)
    client = oci.object_storage.ObjectStorageClient(config)

    deleted = 0
    next_start = None

    while True:
        kwargs = {"namespace_name": namespace, "bucket_name": bucket_name, "limit": 1000}
        if next_start:
            kwargs["start"] = next_start

        response = client.list_objects(**kwargs)
        objects = response.data.objects

        if not objects:
            break

        for obj in objects:
            client.delete_object(namespace, bucket_name, obj.name)
            deleted += 1
            if deleted % 50 == 0:
                print(f"  Deleted {deleted} objects...")

        if response.data.next_start_with:
            next_start = response.data.next_start_with
        else:
            break

    print(f"OCI: deleted {deleted} objects — done")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-only", action="store_true")
    parser.add_argument("--oci-only", action="store_true")
    args = parser.parse_args()

    do_db  = not args.oci_only
    do_oci = not args.db_only

    if do_db:
        clear_oracle(
            dsn=os.environ["ORACLE_DSN"],
            user=os.environ["ORACLE_USER"],
            password=os.environ["ORACLE_PASSWORD"],
            wallet_dir=os.environ["ORACLE_WALLET_DIR"],
            wallet_password=os.environ["ORACLE_WALLET_PASSWORD"],
        )

    if do_oci:
        clear_oci_bucket(
            config_file=os.environ.get("OCI_CONFIG_FILE", "~/.oci/config"),
            namespace=os.environ["OCI_NAMESPACE"],
            bucket_name=os.environ["OCI_BUCKET_NAME"],
        )


if __name__ == "__main__":
    main()
