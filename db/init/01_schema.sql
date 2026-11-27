-- Applied by PostgreSQL on first initialization of a new volume.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS policy;
CREATE SCHEMA IF NOT EXISTS claims;
CREATE SCHEMA IF NOT EXISTS documents;
CREATE SCHEMA IF NOT EXISTS payment;
CREATE SCHEMA IF NOT EXISTS notification;

-- Only the policy vertical slice needs a table in this milestone.
CREATE TABLE IF NOT EXISTS policy.policies (
    policy_id TEXT PRIMARY KEY,
    coverage_type TEXT NOT NULL CHECK (coverage_type IN ('CASCO', 'LIABILITY')),
    valid_from DATE NOT NULL,
    valid_to DATE NOT NULL,
    deductible_eur NUMERIC(10, 2) NOT NULL CHECK (deductible_eur >= 0),
    CHECK (valid_to >= valid_from)
);
