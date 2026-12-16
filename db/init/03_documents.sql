-- Submitted estimates: metadata in PostgreSQL, original bytes on disk.
-- Safe for new or existing volumes; never overwrite existing document records.
BEGIN;

CREATE SCHEMA IF NOT EXISTS documents;
-- Upgrade existing volumes in place: rows, keys, timestamps and grants are retained.
-- Refuse an ambiguous two-table state instead of ignoring or overwriting metadata.
DO $$
BEGIN
    IF to_regclass('documents.documents') IS NOT NULL THEN
        IF to_regclass('documents.repair_estimates') IS NOT NULL THEN
            RAISE EXCEPTION 'Both documents.documents and documents.repair_estimates exist; reconcile metadata before initialization';
        END IF;
        ALTER TABLE documents.documents RENAME TO repair_estimates;
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS documents.repair_estimates (
    document_id TEXT PRIMARY KEY,
    claim_id TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    storage_key TEXT NOT NULL UNIQUE,
    content_type TEXT NOT NULL CHECK (content_type = 'application/pdf'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE documents.repair_estimates
    ADD COLUMN IF NOT EXISTS sha256_hash TEXT,
    ADD COLUMN IF NOT EXISTS extracted_text TEXT,
    ADD COLUMN IF NOT EXISTS page_count INTEGER,
    ADD COLUMN IF NOT EXISTS extraction_method TEXT;

COMMIT;
