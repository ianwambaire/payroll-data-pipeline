# Payroll Data Pipeline and Submission Service

Backend implementation of the Etaxfiler Track B assessment, using Python.
The supplied CSV contains fictional data. The tax rules are simplified assessment
rules, not a statement of current Kenyan tax law.

## Current milestone

Implemented: monthly PAYE calculator and automated tests. CSV processing, database
storage, API endpoints, and gateway submission are planned and not implemented yet.

## Run the tests

Requires Python 3.10 or newer. This milestone uses only the standard library.
From the repository root:

```bash
python3 -m unittest discover -s tests -v
```

## Run the supplied mock gateway

In a separate terminal:

```bash
python3 mock_gateway.py
```

It listens at `http://127.0.0.1:8099`. The service will submit batches to
`POST /v1/returns/batch` with an `Idempotency-Key` header.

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

1. Clean and validate CSV rows, preserving source line numbers and all exceptions.
2. Resolve duplicates and flag every row belonging to a salary conflict before loading.
3. Store runs and payroll records in SQLite with safe reruns.
4. Expose run, exception, and employee summary endpoints using FastAPI.
5. Persist batches, keys, receipts, and per-record gateway rejections; retry transient
   failures with a bounded policy and respect `Retry-After`.
6. Save the counts and exceptions from a complete sample run and document exact steps.

## How I worked

I used Codex to review the assignment, propose the structure, and help implement
the calculator and tests. The assessment PDFs and supplied mock gateway define
the requirements. This note will be updated as the implementation progresses.

## With more time

After the required pipeline works, consider structured logging and a per-run
data quality report. Keep optional work within the assessment's 6–8 hour budget.
