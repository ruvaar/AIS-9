CREATE SCHEMA IF NOT EXISTS claims;

CREATE TABLE IF NOT EXISTS claims.claims (
    claim_id TEXT PRIMARY KEY,
    policy_id TEXT NOT NULL
        REFERENCES policy.policies(policy_id),
    incident_date DATE NOT NULL,
    incident_text TEXT NOT NULL,
    estimate_hash TEXT,
    total_eur NUMERIC(10, 2)
        CHECK (total_eur >= 0),
    status TEXT NOT NULL DEFAULT 'PENDING',
    decision TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_claims_policy_date
    ON claims.claims (policy_id, created_at);

CREATE INDEX IF NOT EXISTS idx_claims_estimate_hash
    ON claims.claims (estimate_hash);