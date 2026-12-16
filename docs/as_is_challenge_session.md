# Advanced manual AS-IS session (10 claims)

This is the second manual baseline. It uses 10 claims from the 15-case challenge
set and works like the first session: you process each claim by hand, the way a
claims clerk would without the TO-BE system. The results go to
`data/as_is_baseline_challenge.csv`. The first baseline
(`data/as_is_baseline.csv`) is not touched.

Your results from the first session are not in `data/as_is_baseline.csv` on
this branch yet. Please commit that file as well; nobody else will fill it in.

**Blind rule:** use only the session helper, the estimate PDFs, the terms PDF
and the history files listed by the helper. Open
`data/eval_dataset_challenge_15_answer_key.json`, `docs/challenge_dataset.md`,
`tests/test_challenge_dataset.py` and `scripts/generate_challenge_estimates.py`
only after all ten claims are recorded. They contain the expected answers.

## What you may use

- the claim data shown by the helper: policy ID, the date field as the customer
  entered it, the submission date, the customer's description and the path to
  the estimate PDF
- `data/insurance_terms.pdf` (12 articles)
- the policy table and the claim history printed at the start. Historical
  estimates are in `data/estimates/history/` and
  `data/challenge_estimates/history/`.
- a PDF viewer, a calculator and paper notes. No scripts, no AI tools, no hash tools.

Read the customer's text and the estimate as you would in real work. They may
be incomplete, approximate or contradict each other. Policy IDs are test
fixtures, so the same policy ID can appear with different vehicles. Treat each
claim on its own.

## Running the session

```powershell
python -s scripts/as_is_challenge_session.py session
```

Read the terms PDF once before you start; this time is not measured. For each
claim:

1. Press Enter. The claim is shown and the **timer starts**.
2. Check the policy, the coverage, the estimate and the history. Then decide
   APPROVE, REJECT or ESCALATE and write it down with the stated estimate total.
   If you escalate because something is unclear, also write the one question
   you would ask the customer or the workshop.
3. Press Enter to **stop the timer**. The questions afterwards are not timed.

Use the business rules of the process. Approve only covered claims up to
2,000 EUR with no doubts. Reject when the policy was not valid on the incident
date or an exclusion clearly applies. Escalate everything else. The session can
be stopped (Ctrl+C) and continued later, because each claim is saved at once.
If an interruption happens, write it in the notes. The claim can be redone by
clearing its row.

## What you record

| Question | Answer |
|---|---|
| Decision | APPROVE, REJECT or ESCALATE |
| Manual steps | count, see below |
| Policy valid on the date the incident happened? | Y, N, or UNCLEAR if you cannot tell |
| Covered? | Y, N, UNCLEAR or NOT_CHECKED |
| Articles | the articles you relied on, e.g. `4;12` |
| Stated estimate total | the total printed by the workshop, before any excess or deductible, with a dot as the decimal separator (e.g. `1234.56`). Leave it empty only if you rejected because the policy was not valid on the incident date |
| Fraud indicators | what you noticed, or empty |
| Document problems | problems in the estimate itself (amounts, dates, missing parts), or empty |
| Follow-up question | only asked after ESCALATE; empty if you have none |
| Notes | interruptions, difficulties (optional) |

Only write something under fraud or document problems if you think it is a
real problem. Remarks such as "checked, looks fine" belong in the notes.

## What counts as a manual step

The same definition as in the first session. Count each of these every time you
do it:

1. open or read a document (claim data, estimate PDF, terms PDF, history file)
2. look up a record (policy row, history entries of a policy, search by estimate number)
3. one check or comparison (validity dates, an article against the facts, a duplicate comparison)
4. one calculation (for example adding the line items, or a difference)
5. write down a value (amount, articles, question) or the decision

Scrolling within an open document is not a new step. Returning to a document
that you closed is a new step.

## After the session

```powershell
python -s scripts/as_is_challenge_session.py summary          # prints the metrics
python -s scripts/as_is_challenge_session.py summary --write  # also fills the mistake columns
```

The summary compares your rows with the answer key. It reports routing (and
whether an error would pay, reject or escalate wrongly), policy validity,
coverage, citations, extraction (±1 EUR of the stated total), fraud and
document problem detection, handling of unclear cases, and time and steps.
The scoring rules were fixed before the session. The summary refuses to run
while a row is empty. Never fill in time or step values by estimate.
