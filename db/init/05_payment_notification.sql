CREATE TABLE IF NOT EXISTS payment.payouts (
    payout_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id TEXT NOT NULL REFERENCES claims.claims(claim_id),
    amount_eur NUMERIC(10, 2) NOT NULL CHECK (amount_eur > 0),
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS notification.notifications (
    notification_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id TEXT NOT NULL REFERENCES claims.claims(claim_id),
    decision TEXT NOT NULL,
    message TEXT NOT NULL,
    recipient TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
