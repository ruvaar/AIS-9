# Repair documents and Assessment

See the [README](../README.md) for startup, upload and test commands.

## What runs

* FastAPI validates the multipart request. The document service creates a UUID
  key independent of the filename, hashes the original bytes, extracts text,
  writes a new file and commits metadata. A failed insert/commit removes the
  new file. An unreadable PDF still gets an ID so it can be inspected.
* Metadata, content and text require the same claim/document pair. This is
  association checking, not user authentication. Downloads and text reads
  check the stored hash when present; a changed file cannot supply cached text.
  Missing successful extraction causes another bounded attempt on GET, never
  a database update. MCP only reads via the backend.
* LangGraph fetches evidence with `get_estimate_text`, calls the configured
  structured-output LLM with IDs and untrusted text, then validates in Python.
  The model identifies the authoritative version, charges and adjustments.
  Continuations are included; superseded revisions, repeated totals, section
  subtotals and carried balances are not charges. Ambiguity requires review.
* Decimal checks compare quantity × rate (half-up to cents) to the printed
  extension where both are supplied. Gross = charges + additional fees −
  separate discounts + separately added VAT. A discount may be a positive
  magnitude or a signed reduction. Included VAT is not added. Printed net and
  balance are cross-checks, not substitutes for gross. The deductible affects
  the insurer balance only. Unsupported tax bases, unprinted adjustments or
  different rounding conventions need human interpretation.
* `declared_total` is the model's candidate. The declared amount, each line
  amount and separately added VAT must each have a distinct numeric occurrence
  in the text. This cannot prove a number's role or detect every omitted row.
  `declared_total_eur` and `calculated_total_eur` are diagnostic;
  only `total_eur` is validated. It must be positive, within Claims'
  NUMERIC(10,2) range (max 99,999,999.99 EUR) and match exactly. Missing facts,
  ambiguous digits, suspicious instructions, confidence below 0.85 or a
  successful LLM retry also block automation. No policy, risk or payment
  decisions are made here.
* Document problems complete the Assessment job with review required and no
  validated amount. Technical failures (including OCR infrastructure and
  exhausted model attempts) fail the job for bounded Zeebe retries/incident.
  Within one job, transient provider status errors use bounded backoff;
  permanent request errors skip additional model attempts.

## PDF limits and limitations

Digital extraction uses pypdf in content order. Its layout mode improved some
tables but interleaved unrelated sidebar labels with item rows. Multi-page
text gets explicit page markers. Without usable text, or for a large image
object covering at least half the page even with a digital header, PyMuPDF
renders the whole page once for Tesseract instead of adding duplicate text.
Small embedded scans, unusual reading orders, rotations, stamps and poor images
can still hide or distort evidence. Readability does not imply accurate OCR.
Compose defaults to English and Slovenian (`OCR_LANGUAGE=eng+slv`).
For host OCR install Tesseract 5 and the selected languages (default `eng`
without configuration), and set `TESSERACT_CMD` if it is not on PATH.
Local Sauvola thresholding helps preserve decimal separators on noisy scans.

Project safeguards, not insurance standards: 10 MiB per file and 20 pages
limit input/work; 100,000 characters bound the evidence; 200 dpi grayscale,
12 million pixels and 10,000 pixels per side bound rendering. Eight seconds
per OCR call and 20 seconds per extraction subprocess bound stalls. Partial
documents are not returned as complete. These are not a full memory sandbox.

## Existing installations

Do not reset the volume. Before replacing an older container, back up the
database and both file locations, including any uploads kept only inside a
container. Apply the idempotent SQL in the README. It retains the legacy table
rename and refuses to guess if both tables exist. No records are deleted.

1. Inventory `document_id, claim_id, storage_key, sha256_hash` in
   `documents.repair_estimates`. Keep the existing uploads directory; for
   custom host storage set `DOCUMENT_STORAGE_DIR` to that directory. For
   Compose copy retained files into `data/uploads` under their existing keys.
2. To retain old demonstration records, retrieve their original files from
   the previous checkout if needed: `git archive -o legacy-documents.zip 123a7ae data/repair_estimates`.
   Extract elsewhere. Match individual keys and SHA-256 with `Get-FileHash`;
   never overwrite collisions. Investigate missing hashes manually.
3. Alternatively archive the selected obsolete metadata and files. Only after
   confirming ownership and backups, remove individual obsolete rows in an
   explicit transaction matching **ID, key and verified hash**, inspect
   `RETURNING *` and roll back on any discrepancy. Do not delete by prefix.
   Verify retained records with the metadata, text and download endpoints.

## Isolated verification

The integration runner creates a private Compose project with no published
ports. It uses the real schema and policy seed, a separate PostgreSQL volume
and disposable document storage. MCP runs on the test runner's loopback.
The default checks create their own inputs in memory. They do not need any
evaluation assets or provider credentials.

When a dataset is explicitly selected, the runner checks for the required
files before starting Docker. Only the PDF directories are mounted read-only.
The test harness seeds the supplied business history and submits incoming
PDFs via the normal upload API. Incoming submissions do not become history.
Only live tests receive provider settings. Scoring uses the answer key on
the host after teardown, never in the agent prompt. These are component
checks, not end-to-end Camunda evaluations.

Reports are local to the printed project directory. If Docker itself stops
during teardown, inspect the exact printed project with
`docker compose -f compose.test.yaml -p ais9test-<id> ps -a`. Only after
verifying the ID, use the same prefix with `down --volumes --rmi local`.
Never prune or reset the application volume.
