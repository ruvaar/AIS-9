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

ALTER TABLE documents.repair_estimates
    ADD COLUMN IF NOT EXISTS sha256_hash TEXT,
    ADD COLUMN IF NOT EXISTS extracted_text TEXT,
    ADD COLUMN IF NOT EXISTS page_count INTEGER,
    ADD COLUMN IF NOT EXISTS extraction_method TEXT;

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

-- SHA-256 of the committed PDF bytes. Do not overwrite existing hashes or
-- backfill an ID whose storage key no longer points at the seeded file.
UPDATE documents.repair_estimates AS estimate
SET sha256_hash = fixture.sha256_hash
FROM (VALUES
    ('RE-C001-VALID', '6d557a1a22ded698c69e48954f2a97e389474ee4f689f7716bf3f81d8a2eb9c2'),
    ('RE-C002-VALID', '8f069cb032aaf8c085d92d4b83500199f3223d0a3146a9a703ea4d0de1e0cfd6'),
    ('RE-C003-VALID', '8e5ec7e09398f998f99e388b7789bb522d91ec7f4413b7866ce72c9691441556'),
    ('RE-C004-VALID', '72db0e7c8309235bcba6047cda631baef769a83aaf5be5353229737a4209c7f0'),
    ('RE-C005-VALID', '9e61572f773e4777189f377585b37451f7d2aa2b8e968cb6ab7634fc1c194261'),
    ('RE-C001-INCORRECT_TOTAL', 'fb946069077c6e4e8ee5ed66e003b66fc3b917818fc517f4b3c8187659121a3a'),
    ('RE-C002-MISSING_TOTAL', '15fd22206ee09cd0f647a3699a521a2c1551a395148667bc0e7e30b2572082db')
) AS fixture(document_id, sha256_hash)
WHERE estimate.document_id = fixture.document_id
  AND estimate.storage_key = fixture.document_id || '.pdf'
  AND estimate.sha256_hash IS NULL;

COMMIT;
