-- Synthetic submissions: metadata in PostgreSQL, PDF bytes on the filesystem.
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

-- storage_key is assigned by the system, independently of original_filename.
-- No foreign key: the Claims table is not implemented yet.
INSERT INTO documents.repair_estimates
    (document_id, claim_id, original_filename, storage_key, content_type, created_at)
VALUES
    ('RE-C001-VALID', 'C001', 'Atlas estimate.pdf', 'RE-C001-VALID.pdf', 'application/pdf', '2026-11-21T12:00:00Z'),
    ('RE-C002-VALID', 'C002', 'Birch quotation.pdf', 'RE-C002-VALID.pdf', 'application/pdf', '2026-11-21T12:00:00Z'),
    ('RE-C003-VALID', 'C003', 'Cedar proposal.pdf', 'RE-C003-VALID.pdf', 'application/pdf', '2026-11-21T12:00:00Z'),
    ('RE-C004-VALID', 'C004', 'Atlas estimate.pdf', 'RE-C004-VALID.pdf', 'application/pdf', '2026-11-21T12:00:00Z'),
    ('RE-C005-VALID', 'C005', 'Birch quotation.pdf', 'RE-C005-VALID.pdf', 'application/pdf', '2026-11-21T12:00:00Z'),
    ('RE-C001-INCORRECT_TOTAL', 'C001', 'Atlas revised estimate.pdf', 'RE-C001-INCORRECT_TOTAL.pdf', 'application/pdf', '2026-11-21T13:00:00Z'),
    ('RE-C002-MISSING_TOTAL', 'C002', 'Birch draft quotation.pdf', 'RE-C002-MISSING_TOTAL.pdf', 'application/pdf', '2026-11-21T13:00:00Z')
ON CONFLICT (document_id) DO NOTHING;

COMMIT;
