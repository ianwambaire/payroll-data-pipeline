# Payroll Data Pipeline

A FastAPI service that cleans a payroll CSV, calculates monthly PAYE, and submits valid records to the supplied mock gateway. SQLite stores the calculations, import history, and submission receipts. The sample data is fictional, and the calculator uses the simplified rates in the assessment.

## Setup

Use Python 3.11 or newer. From the repository root, create a virtual environment and install the dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Run the sample

Start the API in the activated environment. Use a new database filename if you want to repeat the demonstration from scratch.

```bash
PAYROLL_DATABASE=demo.sqlite3 python -m uvicorn payroll.api:app --host 127.0.0.1 --port 8000
```

In a second terminal, from the repository root, start the mock gateway and leave both servers running.

```bash
python3 mock_gateway.py
```

Upload the sample from a third terminal.

```bash
curl -fsS -F "file=@payroll_sample.csv" http://127.0.0.1:8000/runs
```

The upload returns HTTP 201 and a run ID. Replace `1` below with that ID if you're using an existing database.

```bash
curl -fsS http://127.0.0.1:8000/runs/1
curl -fsS http://127.0.0.1:8000/runs/1/exceptions
curl -fsS http://127.0.0.1:8000/employees/P126478448V/summary
curl -fsS -X POST 'http://127.0.0.1:8000/runs/1/submit?batch_size=10'
curl -fsS http://127.0.0.1:8000/runs/1/submissions
```

The same endpoints are available in the [interactive API docs](http://127.0.0.1:8000/docs).

| Check | Expected result with a fresh database |
| --- | --- |
| First upload | 64 read, 47 loaded, 11 rejected, 2 duplicates dropped, 4 conflicting rows |
| Exceptions | 15 rows with source line numbers and reasons |
| Employee summary | KES 15,503.60 PAYE in August and October. September is flagged as a conflict. |
| Submit | 47 accepted across five batches, with one receipt per batch |
| Submit again | Same receipts and attempt counts |
| Upload again | New run ID, 0 loaded, 47 already present |

With a fresh mock gateway, the five batches take seven attempts because one receives HTTP 503 and another receives HTTP 429 before succeeding. The [saved sample run](examples/sample-run.json) contains the counts, exceptions, receipts, and repeat import results.

## Design decisions and assumptions

- **Cleaning.** The CSV header must contain the seven supplied columns once each, in any order. The importer trims whitespace, uppercases PINs, parses decimal salaries with optional KES and correctly grouped commas, and normalizes supported period formats to `YYYY-MM`. Invalid PINs, nonpositive or unreadable salaries, and periods outside 2026 become row exceptions. Invalid UTF-8 or a malformed CSV structure fails the upload.
- **Duplicates and conflicts.** A normalized PIN and month identify one payroll record. When salaries agree, the first row's descriptive fields are kept. When salaries differ within a file, all rows in the group are flagged. A later import with a different salary preserves the earlier record and flags it for review. Conflicted records are excluded from employee summaries and new submissions.
- **PAYE.** Rates and bands live in [payroll/tax_rules.py](payroll/tax_rules.py). The calculator uses `Decimal`, rounds deductions half up before subtracting them from gross pay, and applies each rate only to its taxable slice. SQLite stores money as decimal text, and the API returns it as strings.
- **Import history.** One transaction writes the run, its row outcomes, and new payroll records. A unique constraint on PIN and period prevents duplicate payroll records, while each upload preserves its own audit trail.
- **Submission.** The service saves each batch's payload and idempotency key before sending. Retries reuse both, honor `Retry-After`, and allow at most four attempts per batch. SQLite stores receipts and individual rejection reasons. Inspect each batch and item state in the response to see what the gateway accepted. A batch deferred by a long `Retry-After` can be resumed by calling submit again after its saved retry time. The mock gateway keeps its receipt and idempotency history in memory, so leave it running when testing recovery.

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite covers the supplied PAYE examples, tax band boundaries, cleaning, database reruns, and the API. Gateway integration tests start an isolated mock server on a local port and verify retries, receipts, and record-level rejections.

## With more time

I'd add a review workflow for salary conflicts and gateway rejections, a worker to resume deferred batches automatically, and authentication and access controls for deployment with real payroll data.

## How I worked

I worked through the assessment in stages and verified each part locally. I ran the test suite, exercised the API with curl, and checked the sample import counts, exception rows, and gateway receipts. I used Codex to help interpret the brief, write parts of the implementation and tests, and debug issues along the way.

## References

- The Track B assessment brief defines the PAYE rules and CSV validation requirements. The supplied `mock_gateway.py` documents the submission contract.
- [FastAPI file upload documentation](https://fastapi.tiangolo.com/tutorial/request-files/) covers the multipart CSV upload.
- [RFC 9110, §10.2.3](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3) defines the two supported `Retry-After` formats.
