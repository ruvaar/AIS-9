"""Populate missing extraction results explicitly: python -m backend.documents.backfill."""

from contextlib import contextmanager

from fastapi import HTTPException
from psycopg import Connection

from backend.db import get_connection
from backend.documents.router import read_extraction


def backfill(connection: Connection) -> int:
    rows = connection.execute(
        "SELECT document_id, storage_key, sha256_hash FROM documents.repair_estimates "
        "WHERE extracted_text IS NULL OR page_count IS NULL OR extraction_method IS NULL"
    ).fetchall()
    updated = 0
    for row in rows:
        try:
            result = read_extraction(row)
        except (HTTPException, OSError):
            print(f"{row['document_id']}: storage unavailable")
            continue
        if result.error:
            print(f"{row['document_id']}: {result.error}")
            continue
        updated += connection.execute(
            "UPDATE documents.repair_estimates SET extracted_text = %s, page_count = %s, extraction_method = %s "
            "WHERE document_id = %s AND storage_key = %s AND sha256_hash IS NOT DISTINCT FROM %s "
            "AND (extracted_text IS NULL OR page_count IS NULL OR extraction_method IS NULL)",
            (result.text, result.page_count, result.extraction_method,
             row["document_id"], row["storage_key"], row["sha256_hash"]),
        ).rowcount
    return updated


if __name__ == "__main__":
    with contextmanager(get_connection)() as connection:
        count = backfill(connection)
    print(f"Backfilled {count} repair estimates.")
