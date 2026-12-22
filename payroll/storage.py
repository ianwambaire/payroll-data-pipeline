"""SQLite persistence with atomic runs and decimal money stored as text."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import TextIO

from payroll.cleaning import CleanRow, clean_csv, normalize_pin
from payroll.tax import calculate_payroll


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    rows_read INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS payroll_records (
    id INTEGER PRIMARY KEY,
    kra_pin TEXT NOT NULL,
    period TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    full_name TEXT NOT NULL,
    department TEXT NOT NULL,
    payment_date TEXT NOT NULL,
    gross_salary TEXT NOT NULL,
    nssf TEXT NOT NULL,
    shif TEXT NOT NULL,
    housing_levy TEXT NOT NULL,
    taxable_pay TEXT NOT NULL,
    tax_before_relief TEXT NOT NULL,
    paye TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready' CHECK(status IN ('ready', 'conflict')),
    deleted_at TEXT,
    first_run_id INTEGER NOT NULL REFERENCES runs(id),
    first_line_number INTEGER NOT NULL,
    UNIQUE(kra_pin, period)
);
CREATE TABLE IF NOT EXISTS run_rows (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    line_number INTEGER NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('loaded', 'already_present', 'rejected', 'duplicate', 'conflict')),
    original_values TEXT NOT NULL,
    reasons TEXT NOT NULL,
    payroll_id INTEGER REFERENCES payroll_records(id),
    PRIMARY KEY(run_id, line_number)
);
CREATE INDEX IF NOT EXISTS run_rows_outcomes ON run_rows(run_id, outcome);
"""


class PayrollStore:
    def __init__(self, database: str | Path):
        self.database = str(database)
        if self.database == ":memory:":
            raise ValueError("Use a file-backed database; operations own separate connections")
        with closing(self._connect()) as connection, connection:
            connection.executescript(SCHEMA)
            connection.execute("BEGIN IMMEDIATE")
            if "deleted_at" not in {row["name"] for row in connection.execute("PRAGMA table_info(payroll_records)")}:
                connection.execute("ALTER TABLE payroll_records ADD COLUMN deleted_at TEXT")

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _save_row(connection, run_id, source, outcome, reasons=(), payroll_id=None):
        connection.execute(
            "INSERT INTO run_rows VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, source.line_number, outcome, json.dumps(source.values),
             json.dumps(reasons), payroll_id),
        )

    @staticmethod
    def _insert_payroll(connection, row: CleanRow, run_id: int) -> int:
        money = asdict(calculate_payroll(row.gross_salary))
        columns = ("kra_pin", "period", "employee_id", "full_name", "department", "payment_date",
                   *money, "first_run_id", "first_line_number")
        values = (row.kra_pin, row.period, row.employee_id, row.full_name, row.department,
                  row.payment_date, *(str(value) for value in money.values()), run_id, row.source.line_number)
        return connection.execute(
            f"INSERT INTO payroll_records ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
            values,
        ).lastrowid

    def ingest(self, stream: TextIO, filename: str) -> dict:
        # Parse before writing; malformed CSV never leaves a partial run.
        result = clean_csv(stream)
        with closing(self._connect()) as connection, connection:
            # Prevent concurrent writers racing between lookup and insertion.
            connection.execute("BEGIN IMMEDIATE")
            run_id = connection.execute(
                "INSERT INTO runs(filename, rows_read) VALUES (?, ?)",
                (filename, result.rows_read),
            ).lastrowid
            for outcome, issues in (("rejected", result.rejected), ("conflict", result.conflicts)):
                for issue in issues:
                    self._save_row(connection, run_id, issue.source, outcome, issue.reasons)
            for pin, period in result.conflict_keys:
                connection.execute(
                    "UPDATE payroll_records SET status = 'conflict' WHERE kra_pin = ? AND period = ?",
                    (pin, period),
                )

            outcomes = {}
            for row in result.clean_rows:
                existing = connection.execute(
                    "SELECT * FROM payroll_records WHERE kra_pin = ? AND period = ?",
                    (row.kra_pin, row.period),
                ).fetchone()
                if existing is not None:
                    payroll_id = existing["id"]
                    if existing["deleted_at"] is not None:
                        outcome, reasons = "conflict", (f"Record {payroll_id} was deleted and requires explicit restoration",)
                    elif existing["status"] == "conflict" or Decimal(existing["gross_salary"]) != row.gross_salary:
                        outcome = "conflict"
                        reasons = (f"salary conflict or unresolved conflict with stored record {payroll_id}; "
                                   f"original run {existing['first_run_id']}, line {existing['first_line_number']}, "
                                   f"gross salary {existing['gross_salary']}; human review required",)
                        connection.execute("UPDATE payroll_records SET status = 'conflict' WHERE id = ?", (payroll_id,))
                    else:
                        outcome, reasons = "already_present", (f"identical salary already stored as record {payroll_id}",)
                else:
                    payroll_id = self._insert_payroll(connection, row, run_id)
                    outcome, reasons = "loaded", ()
                outcomes[row.source.line_number] = (outcome, payroll_id, reasons)
                self._save_row(connection, run_id, row.source, outcome, reasons, payroll_id)

            for issue in result.duplicates:
                outcome, payroll_id, reasons = outcomes[issue.duplicate_of_line]
                if outcome == "conflict":
                    self._save_row(connection, run_id, issue.source, "conflict", reasons, payroll_id)
                else:
                    self._save_row(connection, run_id, issue.source, "duplicate", issue.reasons, payroll_id)
        return self.get_run(run_id)

    def get_run(self, run_id: int) -> dict | None:
        with closing(self._connect()) as connection:
            run = connection.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if run is None:
                return None
            counts = {row["outcome"]: row["n"] for row in connection.execute(
                "SELECT outcome, count(*) AS n FROM run_rows WHERE run_id = ? GROUP BY outcome", (run_id,)
            )}
            return {**dict(run), "loaded": counts.get("loaded", 0),
                    "already_present": counts.get("already_present", 0), "rejected": counts.get("rejected", 0),
                    "duplicates_dropped": counts.get("duplicate", 0), "conflicts": counts.get("conflict", 0)}

    def get_rows(self, run_id: int, *, exceptions_only: bool = False) -> list[dict]:
        with closing(self._connect()) as connection:
            query = "SELECT * FROM run_rows WHERE run_id = ?"
            if exceptions_only:
                query += " AND outcome IN ('rejected', 'conflict')"
            return [{**dict(row), "original_values": json.loads(row["original_values"]),
                     "reasons": json.loads(row["reasons"])}
                    for row in connection.execute(query + " ORDER BY line_number", (run_id,))]

    def employee_summary(self, pin: str) -> list[dict]:
        pin = normalize_pin(pin)
        with closing(self._connect()) as connection:
            return [dict(row) for row in connection.execute(
                "SELECT period, gross_salary, nssf, shif, housing_levy, taxable_pay, tax_before_relief, paye "
                "FROM payroll_records WHERE kra_pin = ? AND status = 'ready' AND deleted_at IS NULL ORDER BY period", (pin,)
            )]

    def list_payroll_records(self) -> list[dict]:
        """Return saved payroll records for the stage-two records workspace."""
        with closing(self._connect()) as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM payroll_records WHERE deleted_at IS NULL ORDER BY full_name, kra_pin, period"
            )]
