# Payroll workspace

The React 19 and TypeScript workspace lets users search, view, create, edit and delete monthly payroll records. The FastAPI backend cleans CSV imports, calculates PAYE and stores the results in SQLite. It also supports batch submission to the supplied mock gateway. All sample data is fictional and the calculator uses the assessment rates.

## Public demo

[Open the live payroll demo](https://ian-payroll-demo.9mz440rkbzc68.us-east-1.cs.amazonlightsail.com/)

Search for `Employee 5000` and open the record to review its PAYE breakdown.
Use fictional data only. Visitors share changes, and the database resets to
5,000 fictional records on restart. Gateway submission is disabled in the demo.

AWS Lightsail runs a single Docker container. The Dockerfile builds React and
starts `python -m payroll.demo`, which serves the workspace and its API under
`/api` on the same host.

To preview this version locally after installing the dependencies below, run
`npm --prefix frontend ci`, then `VITE_PUBLIC_DEMO=true npm --prefix frontend run build`
and `python -m payroll.demo`. Open http://localhost:8000 and search for
`Employee 5000`. Stop the server with Ctrl+C.

## Setup

Use Python 3.11 or newer and Node.js 22 with npm. From the repository root, create a virtual environment and install the dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## React workspace (stage two)

The React 19 and TypeScript workspace lives in `frontend/`. It reads saved payroll
records through `GET /payroll-records`, imports CSVs through the original
`POST /runs`, and displays each employee's calculation breakdown. Add records
from the workspace and open a record to edit or delete it.

For the 5,000-record search demo, run the seed script once from the repository root:

```bash
.venv/bin/python -m payroll.seed
```

The script generates 5,000 fictional employees and runs them through the CSV
cleaner and PAYE calculator. It refuses to overwrite an existing database.
To repeat the demo from scratch, pass `--database another-demo.sqlite3` and use
that filename when starting the API.

Start the backend from the repository root:

```bash
PAYROLL_DATABASE=search-demo.sqlite3 .venv/bin/python -m uvicorn payroll.api:app --host 127.0.0.1 --port 8000
```

In another terminal, install the frontend dependencies and start Vite:

```bash
cd frontend
npm ci
npm run dev
```

Open [the workspace](http://127.0.0.1:5173). For the original CSV demo, start
the API with a separate empty database and select **Import CSV** to load
`payroll_sample.csv`. That import should show 47 records. The Vite development
proxy forwards `/api` requests to FastAPI on port 8000. The existing backend
instructions below also describe the gateway process.

Run `npm run build` from `frontend/` to type-check and build the production bundle.

### Live search

Type `Employee 5000` in the search box. The list should narrow to a single
record. Clear the search to return to 5,000 records. The input updates on every
keystroke. React's `useDeferredValue` lets the filtered list catch up separately.
The browser filters the loaded records by name, PIN, employee ID or department
and renders 12 rows per page. This keeps the demo simple at 5,000 records.

The stage-two API extends the original routes with:

| Method and path | Purpose |
| --- | --- |
| `GET /payroll-totals` | Count active records, unique PINs and flagged records, and sum ready PAYE |
| `GET /payroll-records` | List active records |
| `GET /payroll-records/{id}` | View a record |
| `POST /payroll-records` | Create a manual entry and calculate its PAYE |
| `PUT /payroll-records/{id}` | Update details and recalculate PAYE |
| `DELETE /payroll-records/{id}` | Hide a record while preserving its audit history |
| `POST /payroll-records/{id}/restore` | Restore a deleted record for undo |

PIN and month remain the record's identity during edits. Records reserved in a
gateway batch cannot be updated or deleted. Reimporting a deleted record requires
explicit review rather than silently restoring it. Existing SQLite databases gain
the nullable `deleted_at` column when the service starts.

The frontend's `useOptimistic` preview shows creates, edits and deletions during
the HTTP request. PAYE is calculated by the backend; a pending salary displays
“Calculating…” until confirmed. Failed requests discard the optimistic change
and show a message. For example, adding a second record with the same PIN and
month produces a real HTTP 409 and rolls back the preview.

The totals and records list load independently. Each section reads its request
with React 19's `use()` inside Suspense. A pending request shows a skeleton.
If it fails, the section's error boundary offers a retry that starts a fresh
request for that section. Successful edits, creates and deletes refresh totals.

To demonstrate recovery, block `/api/payroll-totals` in browser developer tools
and reload. Search the records while the totals show an error. Unblock the URL
and select **Retry totals**. The search stays in place. Repeat with
`/api/payroll-records` to see the totals remain visible.

### Command palette

Press **Cmd+K** or **Ctrl+K**, or select **Commands** in the toolbar. Type
`create` to find **Add record**, or `conflicts` to find records needing review.
Use the arrow keys to move through matches, Enter to run a command, and Esc
to dismiss the palette. The shortcut pauses while another dialog is open.

The custom `useCommandPalette` hook registers the shortcut and removes its
listener on cleanup. A React portal mounts the native dialog under the document
body. The dialog keeps focus inside while open, and the search field uses
`aria-activedescendant` to identify the selected command.

### Undo and redo

Use the curved arrows in the toolbar or search for **Undo last change** and
**Redo last change** in the command palette. The workspace remembers the last
five successful edits and deletions. A new edit or deletion clears redo history.
Reloading the page, refreshing records or importing a CSV resets both stacks.

The reducer moves an action between stacks only after the API confirms it.
Undoing an edit sends its previous values with PUT, and redoing it sends the
saved values again. Undoing a deletion calls the restore endpoint, preserving
the record ID. Redo sends DELETE. A failed request rolls back the preview and
leaves the action available to retry. History belongs to the current browser
session. The API does not detect concurrent edits from another browser.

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

For the browser suite, stop any development servers on ports 8000 and 5173.
From the repository root, run:

```bash
cd frontend
npm ci
npx playwright install chromium
npm test
npm run build
```

The suite starts both servers with a temporary database and exercises all five
React features. It types through 5,000 records at phone width, delays and fails
each section independently, runs keyboard commands, checks rollback on a real
duplicate, and compares undo and redo results with the API. To use installed
Google Chrome instead of downloading Chromium, run `PLAYWRIGHT_CHANNEL=chrome npm test`.

For the backend suite, return to the repository root and activate the Python environment:

```bash
python -m unittest discover -s tests -v
```

The suite covers the supplied PAYE examples, tax band boundaries, cleaning, database reruns, and the API. Gateway integration tests start an isolated mock server on a local port and verify retries, receipts, and record-level rejections.

## With more time

I'd add record versions to prevent one user's undo from overwriting another user's edit. For larger datasets I'd move filtering and pagination to the API. A deployment handling real payroll data would also need authentication and access controls.

## How I worked

I used Codex to help interpret the brief, implement the backend and React workspace, write tests and debug issues. I exercised the API with curl and checked the sample import counts, exceptions and gateway receipts. The frontend uses Lucide for icons and Playwright for browser checks.

## References

- The Track B assessment brief defines the PAYE rules and CSV validation requirements. The supplied `mock_gateway.py` documents the submission contract.
- [FastAPI file upload documentation](https://fastapi.tiangolo.com/tutorial/request-files/) covers the multipart CSV upload.
- [RFC 9110, §10.2.3](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3) defines the two supported `Retry-After` formats.
