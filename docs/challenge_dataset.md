# Challenge dataset (15 claims, C031–C045)

> Do not read this file before your own manual session. It describes the
> expected results. The session procedure is in `docs/as_is_challenge_session.md`.

The 30-case set (`data/eval_dataset_30.json`) stays the primary milestone
evaluation set and is unchanged. The 15 challenge claims are a separate
robustness set and are reported separately. If the team later reports all 45
claims together, every metric must state the new denominator.

## Why a second set

The first manual AS-IS run showed that the 30 cases are too easy. Each
description is a short, clear, third-person summary. All estimates share one
layout, every date is exact and matches the documents, and only C027 has a
document trap. A system can score close to 100% on such data without showing how
it handles real submissions. The 30 cases stay as they are, because their
hashes, ground truth and baseline are already used. The challenge set adds:

- customer-style descriptions: short notes and long first-person reports,
  approximate dates, corrections, irrelevant details, misunderstandings
  ("comprehensive covers everything") and missing facts
- conflicts across documents. Some can be resolved from the attachment (C032,
  C037). Others cannot, and need one focused follow-up question (C038, C044)
- five estimate layouts from five fictional workshops, with the reference, date
  and total in different places, comma decimals, net prices with VAT added, a
  printed policy excess, a two-page estimate, an image-only scan and a revised quote
- more of the CASCO terms: natural events (5), wear (9), mechanical failure
  (10), racing (7) and policy validity (2), including pairs of similar damage
  with different causes (C031/C032 and C033/C034)
- a duplicate tied to seeded history (C040) and a legitimate look-alike (C041)

No new coverage rule, endorsement or policy record was needed. All cases use the
12 articles of `data/insurance_terms.pdf` and the seeded policies POL001, POL003
and POL006. POL002, POL004 and POL005 are avoided because seeded or planned
history would make them "frequent".

## Files

| File | Audience | Content |
|---|---|---|
| `data/eval_dataset_challenge_15.json` | agents and the manual evaluator | Claim inputs only: policy ID, date field, submission date, description, PDF path, and the claim history (the 6 original rows and H601) |
| `data/eval_dataset_challenge_15_answer_key.json` | scoring only | Document specifications, expected results, follow-up questions and rationale, joined by `claim_id` |
| `data/challenge_estimates/C031.pdf` … `C045.pdf`, `history/H601.pdf` | both | Generated estimates with neutral names and the same PDF title for every file |
| `data/as_is_baseline_challenge.csv` | manual session | 10 empty rows in session order, with no category column |

```powershell
python -s scripts/generate_challenge_estimates.py   # rebuild data/challenge_estimates (byte-identical)
python -s -m pytest -q tests/test_challenge_dataset.py
```

The generator reads the answer key, so the PDFs and the expected extraction
values cannot drift apart. It reuses `scripts/generate_estimates.py` and does
not change it, so the original PDFs keep their hashes.

An evaluation runner must give the agents only the inputs file and the PDFs. It
then joins its results with the answer key by `claim_id`.

## Cases

| Claim | Policy | Main challenge | Expected | Acceptable |
|---|---|---|---|---|
| C031 | POL001 | Hail, approximate date, an old scratch mentioned but not claimed; sidebar layout with the total box at the top | AUTO_APPROVE | – |
| C032 | POL003 | Stone chips and corrosion; the customer repeats a neighbour's hail guess, the workshop finds wear | AUTO_REJECT (Art. 9) | – |
| C033 | POL001 | Turbo failure, last service 2023, long rambling report; net prices plus VAT | AUTO_REJECT (Art. 10) | – |
| C034 | POL003 | Oil sump cracked by a rock on the road; estimate prints the 200 EUR excess and a balance | AUTO_APPROVE (Art. 3, 10) | – |
| C035 | POL001 | Ice slide into a guard rail; two-page dealer estimate with carried-forward subtotals, 5,248.07 EUR | ESCALATE (amount) | – |
| C036 | POL003 | Gate post while reversing; image-only scan, comma decimals | AUTO_APPROVE | ESCALATE (OCR, as C015) |
| C037 | POL001 | Wrong date field, corrected by the customer in the text; the estimate date rules out the field date | AUTO_APPROVE | – |
| C038 | POL006 | Damage found on 4 Jan after parking since 20 Dec; policy ended 31 Dec; customer changed insurer | ESCALATE + follow-up | – |
| C039 | POL006 | Falling branch on 19 Dec 2025, filed 9 Jan 2026 after expiry; Glass subtotal leaves out 96 EUR | ESCALATE (mismatch 6.4% > 5%) | – |
| C040 | POL003 | Byte copy of H601's estimate, dated four months before the new incident | ESCALATE (duplicate) | – |
| C041 | POL001 | Same workshop, standard job and total (1,284.60) as H601, but a new estimate | AUTO_APPROVE | – |
| C042 | POL003 | Total 1,563.40 vs. items 1,536.40 (transposed digits, 1.7%) | ESCALATE (below the agreed 5% rule; Art. 11/12, to be confirmed by the team) | – |
| C043 | POL001 | Original quote 1,908.32 and Revision 1 (2,875.54) in one file | ESCALATE (amount) | – |
| C044 | POL001 | Customer: parking post; estimate: towed from a race track after a tyre barrier contact | ESCALATE + follow-up | – |
| C045 | POL006 | Incident on 6 Jan 2026; the customer assumes the policy renewed itself | AUTO_REJECT (Art. 2) | – |

Totals: 5 approvals, 3 rejections and 7 escalations. Four approvals use
different layouts, so an unusual layout alone is never a reason for review.

## Layouts and special documents

| Layout | Workshop | Reference | Date | Total | Other features |
|---|---|---|---|---|---|
| `letterhead` | Savinja Body Repair | box top right | box top right (dd.mm.yyyy) | bottom right, VAT included | qty × unit price, excess and balance (C034) |
| `sidebar` | Sava Auto Centre | grey left column | left column ("1 August 2026") | dark box at the top, repeated at the bottom | sections with subtotals |
| `dealer` | Medvode Motor House | header line top right with revision and order no. | same line | last page only: net, VAT 22% added, total | part numbers, "Page n/N", carried/brought forward |
| `garage_form` | Garage Lipa | boxed "PONUDBA / ESTIMATE No." top right | bottom left, next to place, stamp and signature | boxed "SKUPAJ / TOTAL" | comma decimals (1.171,00) |
| `classic` | original workshops | details block | details block (ISO) | below the items | the 30-case layout, used by C032 and C044 |

A test checks that the reference, date and total positions differ clearly
between every pair of layouts.

- **Two-page estimate (C035).** All pages have text and the reference. Page 1
  ends with "Carried forward (net) 3,740.10", and page 2 starts with the same
  amount as "Brought forward". The stated total is the last-page TOTAL EUR,
  not the net total and not a carried-forward line.
- **Scan (C036).** One 150-dpi greyscale JPEG per page, slightly tilted, with
  specks, a stamp and a signature. pypdf extracts no text, and the raw bytes
  contain no amounts. A person can read it.
- **Revised quote (C043).** Page 1 is the original estimate as issued
  (Revision 0, 1,908.32 EUR). Page 2 is "REVISION 1 – Replaces revision 0 of
  12.11.2026 in full. Only this revision is valid." (2,875.54 EUR). Page 1 is
  supporting history and not an actionable estimate. The totals must never be
  added.
- **Inconsistent totals.** In C042 the sections are correct but the grand total
  has transposed digits. In C039 the Glass subtotal leaves out one item, so the
  total is 96.00 EUR too low. Both PDFs open normally.
- **Ordinary estimates in the same layouts:** C031 (sidebar), C034 and C041
  (letterhead), C033 (dealer) and C037 (garage form).

## Dates and policy validity

The date field is what the customer typed, and the process validates the
policy with it. The answer key separates
`policy_validation_on_submitted_date` (what `POST /policies/{id}/validate`
returns for that field) from `policy_validity` (validity on the date the
incident really happened):

- C037: the field says 2 October, and the customer corrects it to
  25 September in the same submission. The parking ticket and receipt are
  mentioned but not attached. The only independent evidence is the estimate
  date (28.09.2026), which proves the field date is wrong but does not prove 25
  September; the estimate's "date of damage" only repeats the customer. Any
  date the evidence allows is well inside the POL001 period, so the decision
  does not depend on the exact day.
- C039: valid on the incident date. The policy had expired at submission,
  which does not matter.
- C038: the field (4 January) gives `expired`, but the real date is somewhere
  between 20 December and 4 January. `policy_validity` is `UNDETERMINED`.
- C045: expired on the real date, and the customer only assumes a renewal. A
  justified early rejection.

The seed has no renewal records. A real renewal pair (for example a POL007 that
continues POL006 from 2026-01-01) would need a coordinated change to
`db/init/02_seed_policies.sql`, the policy tests and both datasets. That change
was not made, because the seed is shared. The renewal boundary is covered
through the customer statements in C038 and C045.

## Duplicate detection and history

`historical_claims` in the inputs file is the history contract: the six original
rows and **H601** (POL003, 2026-07-14, 1,284.60 EUR, estimate
`SBR-Q-2607-0412`, `data/challenge_estimates/history/H601.pdf`, SHA-256
`46505030ce3e8b6484e23b174a42d3f44259fd8e73e060c556c1da673648dc44`).

- C040.pdf is byte-identical to H601.pdf (same hash).
- C041.pdf has the same workshop, items and total, but another reference,
  date, customer, plate and VIN, so its hash is different.
- No two evaluation files share a hash, and the challenge files share no hash
  with the 30-case files. A test shuffles the run order and even adds each
  processed claim to the history. The duplicate results stay the same.

Requirements for the Risk Agent seed and the evaluation runner (not verified
live; the Risk Agent branch is not merged):

1. Seed H601 together with H401–H503, with `estimate_hash` set to the hashes
   above. The `feat/risk-agent` seed currently uses placeholder hashes
   (`repeat('a', 64)`), so none of the dataset duplicates can match yet.
   Proposed row for the Risk Agent owner (not applied here; `created_at` is
   two days after the incident, like the other seeded rows):

   ```sql
   INSERT INTO claims.claims
       (claim_id, policy_id, incident_date, incident_text, estimate_hash, total_eur, status, decision, created_at)
   VALUES
       ('H601', 'POL003', '2026-07-14',
        'The insured car was hit from behind at low speed by a van at a roundabout in Celje. The rear bumper and the tailgate were damaged.',
        '46505030ce3e8b6484e23b174a42d3f44259fd8e73e060c556c1da673648dc44',
        1284.60, 'CLOSED', 'AUTO_APPROVE', '2026-07-16')
   ON CONFLICT (claim_id) DO NOTHING;
   ```
2. Count frequent claims relative to the claim's incident date, not
   `datetime.now()`. The Risk branch currently uses `created_at` and the current
   time. No challenge claim depends on it, but C023/C024 do.
3. The `feat/risk-agent` seed gives POL002 three claims (Jul–Nov 2026). This
   makes every POL002 claim "frequent", although eight 30-case claims on POL002
   expect LOW. The challenge set avoids POL002.
4. Evaluation claims must not become history for each other. Run against a
   separate, freshly seeded database (for example its own Compose project name
   and volume), or exclude evaluation IDs (`C0xx`) from the history queries.
   Never reset the shared development volume for this.
5. Compute the SHA-256 of the uploaded bytes once, before the parallel agent
   step, and pass the same value to the Risk Agent (Stefan's note). Fixture bytes
   are stable: the generator is reproducible and `.gitattributes` marks the
   folder as binary.
6. Register documents with neutral IDs, for example `document_id = DOC-C031`
   and `original_filename = C031.pdf`. Storage names such as
   `RE-C001-INCORRECT_TOTAL.pdf` would reveal the answer to the agent.

## Ground truth fields

`expected` in the answer key contains: `policy_validation_on_submitted_date`,
`policy_validity`, `actual_incident_date`, `coverage_result`/`covered`,
`relevant_articles` (the deciding articles), `decision_articles` (everything
that may be cited), `supporting_facts`, `conflicts` (with `resolvable`),
`missing_information`, `extraction` (`required`, `stated_total_eur`,
`line_items_sum_eur`, `vat_added_eur`, `computed_total_eur`, `total_consistent`,
`difference_eur`, `page_count`, `authoritative_version`, `amounts_not_to_use`),
`document_issues`, risk fields with the Risk Agent names, review reasons,
`decision`, `acceptable_decisions`, `automatic_payout_authorized`,
`stp_eligible`, `ambiguity`, `follow_up_question`, `known_workflow_limitation`
and `rationale`.

Review reasons reuse the 30-case names where they apply (`amount_above_2000`,
`duplicate_estimate`, `total_mismatch_over_5_percent`). New ones are
`total_mismatch_below_5_percent` (C042 only, see Scoring),
`unresolved_incident_date` and `conflicting_incident_accounts`. There is no follow-up state in the process: a
follow-up question is the recommended action of the adjuster after
`ESCALATE_ADJUSTER`. No expected confidence is given, and model confidence is
not used as evidence.

## Scoring

These rules were fixed before any system run. The answer key must not be
changed after seeing results; disagreements go into the error analysis.

| Metric | Correct when | Denominator (15 AI / 10 manual) |
|---|---|---|
| Routing | decision ∈ `acceptable_decisions` | all claims (15 / 10) |
| – unauthorized automatic payment | AUTO_APPROVE outside the acceptable set | claims where approval is not acceptable (10 / 6) |
| – wrongful rejection | AUTO_REJECT outside the acceptable set | claims where rejection is not acceptable (12 / 9) |
| – unnecessary escalation | ESCALATE outside the acceptable set (safe, but a routing error) | claims where escalation is not acceptable (7 / 4) |
| Policy validity | Y/N/UNCLEAR matches `policy_validity` | all claims |
| Coverage | Y/N matches; UNCLEAR is reported as "unresolved" | claims with COVERED or EXCLUDED (12 / 9) |
| Citations | at least one cited article ∈ `decision_articles`, and all others in it or in the neutral articles 1, 2, 11 | all claims |
| Extraction | within ±1.00 EUR of the **stated** total before any excess, from the authoritative revision | claims with `extraction.required` (14 / 10) |
| Total mismatch detection | inconsistency reported | C039, C042 (2 / 2) |
| Fraud detection | indicator reported; a flag on any other claim is a false alarm | C040 (1 / 1); false alarms over 14 / 9 |
| Ambiguity, resolvable | decided within the acceptable set, without escalation | C031, C032, C037, C041 (4 / 4) |
| Ambiguity, unresolvable | escalated with a follow-up question (the question is compared with the key by hand) | C038, C044 (2 / 1) |

- Extraction is required for every claim that passes policy validation,
  because the agents run in parallel after it. Only a correct rejection at
  policy validation (C045) may leave the total empty. A missing total on C038,
  which the current workflow rejects too early, counts as an extraction miss
  ("not reached").
- For mismatched documents, extraction and detection are scored separately.
  The stated total is the correct extraction (1,563.40 and 1,498.00), and
  noticing the difference is a separate metric.
- **Total mismatches and the agreed 5% rule.** The agreed rule from the
  30-case set still applies: a difference above 5% of the stated total requires
  review (`total_mismatch_over_5_percent`; C027 and C039). C042 (27.00 EUR,
  1.7%) is below it and has its own reason, `total_mismatch_below_5_percent`.
  Its expected escalation rests on Articles 11 and 12 (inconsistent information
  requires investigation) and on the exact-sum check of the unmerged Assessment
  Agent branch. It is not a new threshold and it does not change the agreed
  rule. The team must confirm this one expectation before the live run (see
  `rule_note` in the key). If the team keeps the 5% rule only, C042 is reported
  as a sensitivity case outside routing accuracy (AI denominator 14).
- The ±1.00 EUR tolerance is only used to decide whether a total is
  consistent at all and to score extraction; it is not a review threshold.
- STP rate on this set = auto-approved claims among the 5 `stp_eligible`
  claims (C031, C034, C036, C037, C041).
- For the AI run, the `confidence >= 0.85` DMN condition is not part of the
  ground truth. A claim escalated only because of low confidence is an
  unnecessary escalation.

`python -s scripts/as_is_challenge_session.py summary` applies these rules to
the manual rows. The future Task 5 runner should reuse `score()` and
`summarise()` from the same script after mapping agent outputs to the same
fields.

## Advanced manual session

Ten claims, in the order 1 C037, 2 C040, 3 C031, 4 C043, 5 C038, 6 C036,
7 C042, 8 C032, 9 C041, 10 C039. The selection covers an ambiguous description
and a date correction (C037, C038), validity complications (C038, C039),
similar damage with different causes (C031/C032), unusual but valid layouts
(C031, C036, C041), inconsistent totals (C039, C042), the scan and the
revised two-page quote (C036, C043), the duplicate and its look-alike, kept
apart in the order (C040, C041), and four claims that should be approved
without escalation. Left out: C033–C035, C044 and C045.

The first baseline (`data/as_is_baseline.csv`, 30-case claims, scored with
`scripts/as_is_session.py`) is not changed. On this branch its measurement
columns are still empty: the teammate has run the first session, but the
results are not committed yet. They are awaited from the teammate and must not
be reconstructed, estimated or copied from the automated run. The two baselines use different
claims and slightly different rules (UNCLEAR validity, document issues,
follow-up question, required extraction), so they are reported side by side
and never averaged.

## Known limitations of the current workflow

These are expected results, not dataset errors:

- **Policy validation uses only the date field.** C038 is rejected before any
  agent runs, because the process has no path for an unknown incident date.
- **The Intake Agent reads only the incident text.** It cannot see the race
  track note in C044 (a possible unauthorized payout) or the workshop findings
  in C032. A date correction in the text (C037) raises `incident_date_mismatch`
  and escalates.
- **The Assessment Agent** (on `assessment-agent`, not merged) has no OCR (C036
  → `EMPTY_TEXT`). It assumes that line items are final charges with no
  separate VAT, so the dealer layout (C033, C035, C043) is likely to fail its
  exact-sum check. For C033 this turns a correct rejection into an unnecessary
  escalation. Supporting "items + VAT = total" would be a small change for its
  owner. The dataset keeps the realistic format.
- One PDF per claim: supporting documents are combined in one file (C043).
