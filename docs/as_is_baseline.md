# Manual AS-IS baseline procedure

Ten claims from the 30-case dataset are processed by hand, as a claims clerk
would without the TO-BE system. The results go to `data/as_is_baseline.csv` and
are later compared with the same ten claims in the automated run.

**Blind rule:** until all ten claims are recorded, do not open
`data/eval_dataset_30.json`, `docs/evaluation_dataset.md` or the test files. They
contain the expected answers. Ideally the person doing this has not designed
the dataset. If a dataset author does it, mention this in the report as a
limitation.

## Selected claims

C001, C004, C005, C006, C007, C010, C012, C015, C023, C027. They cover normal
covered claims (4), a high-value claim (1), an expired policy and an exclusion
(2), fraud signals (2) and an invalid PDF (1). This roughly matches the
non-security categories in the 30-case set. The prompt-injection cases are left
out because they test the automated agents, not a human clerk. The helper shows
the claims in a fixed mixed order (`session_order`), so similar cases do not
follow each other.

## What you may use

- the claim data shown by the helper: policy ID, incident date, description,
  path to the estimate PDF
- `data/insurance_terms.pdf` (12 articles)
- the policy table and the claim-history list printed at the start of the
  session. Historical estimate files are in `data/estimates/history/`.
- a PDF viewer, a calculator and paper notes. No scripts, no AI tools, no hash
  tools.

## Running the session

```powershell
python -s scripts/as_is_session.py session
```

Read the terms PDF once before you start; this time is not measured. For each
claim:

1. Press Enter. The claim is shown and the **timer starts**.
2. Process the claim: check the policy, coverage, the estimate and the history,
   then decide APPROVE, REJECT or ESCALATE (send to an adjuster). Write the
   decision and the accepted repair total on paper.
3. Press Enter to **stop the timer**. Answering the helper's questions
   afterwards is not timed.

Use the same rules as the business process: approve only covered claims up to
2,000 EUR with no doubts. Reject when the policy was not valid or an exclusion
clearly applies. Escalate everything else. Avoid interruptions. If one happens,
write it in the notes, and the claim can be redone by clearing its row. The
session can be stopped and continued later, because each claim is saved at once.

## What counts as a manual step

Count each of these actions every time you do it:

1. open or read a document (claim data, estimate PDF, terms PDF, history file)
2. look up a record (policy row, history entries of a policy, search by estimate number)
3. one check or comparison (validity dates, an article against the facts, a duplicate comparison)
4. one calculation (for example adding the line items, or a difference)
5. write down a value (amount, articles) or the decision

Scrolling within an open document is not a new step. Returning to a document
that you closed is a new step.

## Mistakes (calculated afterwards)

After all ten rows are saved, run:

```powershell
python -s scripts/as_is_session.py summary          # prints averages and mistakes
python -s scripts/as_is_session.py summary --write  # also fills the mistake columns
```

Each of the following counts as one mistake:

- the decision is not an acceptable decision for that claim
- the policy validity is wrong
- the coverage answer is wrong (UNCLEAR and NOT_CHECKED are not counted)
- for claims that should be approved, the accepted total differs from the
  estimate by more than 1 EUR
- a known fraud indicator was not noticed

The summary refuses to run while any row is still empty. Never fill the time or
step columns with estimates.
