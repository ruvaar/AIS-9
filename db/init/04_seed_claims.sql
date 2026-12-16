-- Evaluation history from data/eval_dataset_30.json and data/estimates/history/.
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
    ('H401', 'POL004', '2026-06-18', 'The insured car was hit from behind by another car while waiting at a traffic light. The rear bumper and the boot lid were damaged.',
     'ccc9663c1d818a9530221131ef97600a6188e2185601f083e023f2cc13ace28d', 1390.00, 'CLOSED', 'AUTO_APPROVE', '2026-06-20'),
    ('H402', 'POL004', '2026-08-27', 'While parking in a garage, the driver scraped the left side of the car against a pillar.',
     'd76307cd44a13ab991195eda9dd1d8cf23cfc808b4ef06b4cba8e1e1c8609ca3', 760.00, 'CLOSED', 'AUTO_APPROVE', '2026-08-29'),
    ('H403', 'POL004', '2026-10-09', 'The driver hit a metal bollard at low speed. The front bumper was damaged.',
     '6aed8a2aea75534f40304a074bfa39e296b53a982164afe989276faa99b4c5f5', 1120.00, 'CLOSED', 'AUTO_APPROVE', '2026-10-11'),
    ('H501', 'POL005', '2026-09-05', 'While parking, the driver hit a road sign. The right rear wing was dented.',
     '05f9041561286e9868a48140152a904b63fe99ee7656aae144401f8fd3a34a02', 840.00, 'CLOSED', 'AUTO_APPROVE', '2026-09-07'),
    ('H502', 'POL005', '2026-10-14', 'While reversing in a car park, the driver hit a metal shelter. The rear bumper and the left rear light were damaged.',
     'd9e2eca3c837e508cd31efabca27e44311ddea4e1e29edee75788fa275fe150e', 970.00, 'CLOSED', 'AUTO_APPROVE', '2026-10-16'),
    ('H503', 'POL005', '2026-11-02', 'Minor collision with another car in a roundabout. The front bumper was damaged.',
     '5bc5c6f74c10e6e612e406c331dd796e5bdd0f997013036aee2c07ae1436c196', 1060.00, 'CLOSED', 'AUTO_APPROVE', '2026-11-04')
ON CONFLICT (claim_id) DO NOTHING;
