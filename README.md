# Payroll Data Pipeline and Submission Service

Backend implementation of the Etaxfiler Track B assessment, using Python.
The supplied CSV contains fictional data. The tax rules are simplified assessment
rules, not a statement of current Kenyan tax law.

## Current milestone

Implemented: monthly PAYE calculator, CSV cleaning and classification, SQLite storage,
safe reruns, FastAPI endpoints, and automated tests. Gateway submission is not implemented yet.

## Install

Requires Python 3.11 or newer (the pinned API dependencies require it). Tested on
Python 3.14. From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Use this environment for all commands below. In VS Code, select
`.venv/bin/python` using **Python: Select Interpreter** in the Command Palette.
The virtual environment is ignored by Git.

## Run the tests

After installation, from the repository root:

```bash
python -m unittest discover -s tests -v
```

Tests use temporary databases and never modify your local payroll database.

## Run the API

```bash
python -m uvicorn payroll.api:app --host 127.0.0.1 --port 8000 --reload
```

The default database is `payroll.sqlite3` in the current directory, shared with the
CLI. To use a fresh database for a demonstration without deleting existing data:

```bash
PAYROLL_DATABASE=demo.sqlite3 python -m uvicorn payroll.api:app --host 127.0.0.1 --port 8000
```

In a second terminal, upload the CSV (no gateway is needed for this milestone):

```bash
curl -i -X POST http://127.0.0.1:8000/runs -F "file=@payroll_sample.csv"
```

The response is `201 Created` with run counts and a `Location: /runs/<id>` header.
Use the returned ID in the following commands; `1` is an example for a fresh database:

```bash
curl http://127.0.0.1:8000/runs/1
curl http://127.0.0.1:8000/runs/1/exceptions
curl http://127.0.0.1:8000/employees/P126478448V/summary
```

The employee response contains a normalized `kra_pin` and a `months` list, ordered
by period, with monetary values represented as strings. In this sample Joseph's
September is a conflict, so his summary contains only August and October.

| Method | Route | Result |
| --- | --- | --- |
| POST | `/runs` | Upload UTF-8 CSV as multipart field `file`; calculate and store a run |
| GET | `/runs/{id}` | Counts and run metadata |
| GET | `/runs/{id}/exceptions` | Every rejected/conflicting row with original values, source line, and reasons |
| GET | `/employees/{pin}/summary` | Ready payroll calculations by month |

Generated API reference: [Swagger UI](http://127.0.0.1:8000/docs).
Schema: [OpenAPI JSON](http://127.0.0.1:8000/openapi.json).

### HTTP behavior and API decisions

- `400`: malformed CSV, missing/incorrect headers, or invalid UTF-8. No run is saved.
- `404`: run ID does not exist, including on the exceptions route.
- `413`: uploaded file content exceeds 5 MiB. No run is saved. This check is applied
  after multipart parsing; deployment-level request limits are future work.
- `422`: missing file field, invalid/non-positive run ID, or malformed employee PIN.
- `503`: database error; the response does not expose internal database details.
- Invalid individual records produce a successful `201` run with exceptions, even
  if every row is rejected. Header-only files create a run with zero rows.
- A valid PIN with no ready records returns `200` with an empty `months` list.
  Conflicted records are excluded, as described in the storage decisions below.
- A repeated upload creates another audit run without duplicating payroll records.
- Routes are synchronous so CSV work and SQLite operations run in FastAPI's worker
  thread pool. Responses have explicit Pydantic models for documented JSON contracts.
- The application initializes storage at startup. Its factory accepts a database
  path so HTTP tests are isolated from local data. Client filenames are metadata
  only; path components are removed and uploads are never saved under client paths.
- This is a local assessment API without authentication. Bind it to loopback as
  shown. Authentication, pagination, and background jobs are possible future work.

## Run the supplied mock gateway

In a separate terminal:

```bash
python3 mock_gateway.py
```

It listens at `http://127.0.0.1:8099`. The service will submit batches to
`POST /v1/returns/batch` with an `Idempotency-Key` header.

## Inspect a payroll CSV

```bash
python3 -m payroll.cleaning payroll_sample.csv
```

This prints JSON counts, rejected rows, conflicts, and duplicate logs, including
original field values and reasons. It does not modify the CSV or store anything.
The supplied file produces:

| Classification | Records |
| --- | ---: |
| Rows read (excluding header) | 64 |
| Clean, eligible for loading | 47 |
| Rejected | 11 |
| Duplicates dropped | 2 |
| Conflicting rows | 4 |

These categories reconcile: `64 = 47 + 11 + 2 + 4`. Clean counts are not database
insertion counts. Four conflict rows represent two PIN/month groups.

## Cleaning decisions and assumptions

- Whitespace is trimmed; PINs are uppercased and must match an A/P prefix,
  nine ASCII digits, and one capital letter.
- Supported periods are `2026-MM`, `M/2026` or `MM/2026`, and English abbreviated
  month names such as `Aug 2026` (case insensitive). Other formats are rejected
  rather than guessed. Every accepted period becomes `2026-MM`.
- Salaries accept decimal text, an optional KES prefix, and correctly grouped
  thousands separators. Zero, negative, missing, non-finite, scientific notation,
  and malformed grouping are rejected. Salary precision is preserved.
- Each invalid row retains all PIN, salary, and period validation reasons.
  Descriptive fields and payment dates are trimmed but not otherwise validated;
  the assessment defines rejection rules for PIN, salary, and payroll period.
- Rows are grouped by normalized PIN and period. Equal numeric salaries count
  as duplicates even when descriptive fields differ; keep the first row and
  its metadata. This is an explicit assumption about the assignment's duplicate rule.
- If any valid salary differs within a group, **every** row in that group is a
  conflict, including earlier identical repeats. No row from that group is clean.
  Invalid rows are rejected before grouping and do not create salary conflicts.
- Original values are preserved separately from normalized fields. Line numbers
  refer to the physical starting line, with the header on line 1, including when
  a quoted field spans multiple lines. Blank records and incorrect field counts
  are rejected, not silently skipped.
- The seven supplied columns are required exactly once, in any order. Missing,
  extra, or duplicate headers, empty files, invalid UTF-8, and malformed CSV syntax
  fail the file explicitly. A header-only file has zero records.
- Tests exercise normalization, all-row conflict handling, duplicate logging,
  malformed inputs, source preservation, and exact sample counts and issue lines.

## Run and store the pipeline

```bash
python3 -m payroll.pipeline payroll_sample.csv --database payroll.sqlite3
```

The command prints the persisted run counts and exceptions. It creates the database
if needed. Run it again with the same database to verify rerun behavior:

| Count | First run | Second run |
| --- | ---: | ---: |
| Rows read | 64 | 64 |
| Loaded (new records inserted) | 47 | 0 |
| Already present (same salary) | 0 | 47 |
| Rejected | 11 | 11 |
| Duplicates dropped within file | 2 | 2 |
| Conflicting rows | 4 | 4 |

Every run gets a new ID. Counts reconcile as `rows_read = loaded + already_present
+ rejected + duplicates_dropped + conflicts`. The database still contains just 47
payroll records after two sample runs. Database files are ignored by Git.

## Storage decisions and assumptions

- `runs` records the filename, UTC creation time, and number of records read.
- `run_rows` stores every source row, starting line, original values, outcome,
  reasons, and a payroll-record reference where available. Historical outcomes
  describe what happened during that run and are not rewritten by later imports.
- `payroll_records` stores normalized metadata and calculated deductions/PAYE.
  A database unique constraint on `(kra_pin, period)` prevents duplicate records.
  Money is stored as TEXT and returned as decimal strings, avoiding SQLite floating
  point conversion. Comparisons convert salary strings back to `Decimal`.
- Each run is one transaction. `BEGIN IMMEDIATE` serializes competing writers
  before checking existing salaries. Any calculation or database failure rolls back
  the whole run, including audit rows and changes to existing conflict flags.
  Malformed CSV fails before any run is written; failed attempts are not persisted.
- A repeat with the same salary is `already_present`, not a new load. Stored
  metadata and calculations are preserved; reruns do not apply revised tax rules.
- Cross-file salary differences never overwrite a stored salary. All incoming
  rows in that group become conflicts, and the older stored record is flagged
  `conflict`, preserving its original run/line and amounts for review. A conflict
  found within a later file also flags an older record with the same PIN/month.
- Employee summaries include only records with status `ready`. Unresolved conflicts
  stay blocked even if the original salary is uploaded again. Resolving conflicts
  is a manual review task; no resolution endpoint exists in this milestone.
- Connections are short lived, foreign keys are enabled, and runtime values use
  SQL parameters. SQLite is sufficient for this small single-service assessment;
  schema migrations and larger-scale concurrency are future work.

## Calculation decisions

- `payroll/tax_rules.py` contains the assessment rates, caps, relief, and band widths.
- `payroll/tax.py` contains pure functions: calculation requires no database or API.
- All money uses `Decimal` constructed from strings. Floats are rejected to avoid
  carrying binary floating point errors into financial calculations.
- Each deduction is rounded to two decimals using half-up rounding before it is
  subtracted from gross salary. Taxable pay has a floor of zero.
- Tax bands are progressive: only the portion within each band receives that rate.
  Tax is summed before rounding; personal relief is subtracted and PAYE is floored
  at zero. Gross salary retains its supplied precision.
- Tests cover all four supplied examples, tax band boundaries and adjacent values,
  deduction rounding, the NSSF cap, low salaries, and invalid numeric inputs.

## Planned implementation

1. Persist batches, keys, receipts, and per-record gateway rejections; retry transient
   failures with a bounded policy and respect `Retry-After`.
2. Save the counts and exceptions from a complete sample run and document exact steps.

## How I worked

I used Codex to review the assignment, propose the structure, and help implement
the calculator, CSV cleaner, SQLite storage, API, and tests. I also consulted the
[official FastAPI upload documentation](https://fastapi.tiangolo.com/tutorial/request-files/).
The assessment PDFs and supplied mock gateway define the requirements. This note
will be updated as the implementation progresses.

## With more time

After the required pipeline works, consider structured logging and a per-run
data quality report. Keep optional work within the assessment's 6–8 hour budget.
