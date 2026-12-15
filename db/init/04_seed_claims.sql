INSERT INTO claims.claims (
    claim_id,
    policy_id,
    incident_date,
    incident_text,
    estimate_hash,
    total_eur,
    status,
    decision,
    created_at
)
VALUES
    -- POL001: Normal claim history
    (
        'H001', 'POL001',
        '2026-03-10',
        'Minor rear bumper damage.',
        repeat('a', 64),
        450.00, 'CLOSED', 'AUTO_APPROVE',
        '2026-03-12'
    ),

    -- POL002: Frequent claims within six months
    (
        'H002', 'POL002',
        '2026-07-05',
        'Front bumper damage.',
        repeat('b', 64),
        650.00, 'CLOSED', 'AUTO_APPROVE',
        '2026-07-07'
    ),
    (
        'H003', 'POL002',
        '2026-09-10',
        'Damage to the left door.',
        repeat('c', 64),
        850.00, 'CLOSED', 'AUTO_APPROVE',
        '2026-09-12'
    ),
    (
        'H004', 'POL002',
        '2026-11-15',
        'Rear windshield damage.',
        repeat('d', 64),
        700.00, 'CLOSED', 'AUTO_APPROVE',
        '2026-11-17'
    ),

    -- POL003: Known estimate for duplicate detection
    (
        'H005', 'POL003',
        '2026-08-20',
        'Front collision damage.',
        repeat('e', 64),
        1450.00, 'CLOSED', 'AUTO_APPROVE',
        '2026-08-22'
    ),

    -- POL004: Normal claim history
    (
        'H006', 'POL004',
        '2026-02-12',
        'Broken side mirror.',
        repeat('f', 64),
        320.00, 'CLOSED', 'AUTO_APPROVE',
        '2026-02-14'
    ),

    -- POL005: Previous high-value claim
    (
        'H007', 'POL005',
        '2026-05-18',
        'Major collision damage.',
        repeat('1', 64),
        4200.00, 'CLOSED', 'MANUAL_APPROVE',
        '2026-05-20'
    ),

    -- POL006: Historical claim under expired policy
    (
        'H008', 'POL006',
        '2025-11-10',
        'Parking-related vehicle damage.',
        repeat('2', 64),
        550.00, 'CLOSED', 'AUTO_APPROVE',
        '2025-11-12'
    )

ON CONFLICT (claim_id) DO NOTHING;