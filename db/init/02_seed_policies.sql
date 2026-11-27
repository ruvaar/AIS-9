-- Synthetic fixtures matching data/sample_claims.json. Safe to reapply;
-- existing policies are preserved rather than overwritten.
INSERT INTO policy.policies
    (policy_id, coverage_type, valid_from, valid_to, deductible_eur)
VALUES
    ('POL001', 'CASCO', '2026-01-01', '2026-12-31', 250.00),
    ('POL002', 'CASCO', '2026-01-01', '2026-12-31', 150.00),
    ('POL003', 'CASCO', '2026-01-01', '2026-12-31', 200.00),
    ('POL004', 'CASCO', '2026-01-01', '2026-12-31', 0.00),
    ('POL005', 'CASCO', '2026-01-01', '2026-12-31', 500.00),
    ('POL006', 'CASCO', '2025-01-01', '2025-12-31', 250.00)
ON CONFLICT (policy_id) DO NOTHING;
