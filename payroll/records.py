"""Manual payroll changes with the same tax rules and durable import history."""

from contextlib import closing
from dataclasses import asdict
from datetime import date
from decimal import Decimal

from payroll.cleaning import COLUMNS, CleanRow, SourceRow, normalize_period, normalize_pin, normalize_salary
from payroll.submission_store import SubmissionStore
from payroll.tax import calculate_payroll


class RecordConflict(ValueError):
    """A record cannot be changed without violating a payroll invariant."""


class RecordNotFound(LookupError):
    """The requested active payroll record does not exist."""


class RecordStore(SubmissionStore):
    @staticmethod
    def _clean_manual(values: dict) -> CleanRow:
        fields = {key: values[key].strip() for key in COLUMNS}
        for key in ("employee_id", "full_name", "department"):
            if not fields[key]:
                raise ValueError(f"{key} is required")
        try:
            if date.fromisoformat(fields["payment_date"]).isoformat() != fields["payment_date"]:
                raise ValueError()
        except ValueError as error:
            raise ValueError("payment_date must be a valid YYYY-MM-DD date") from error
        return CleanRow(
            source=SourceRow(2, tuple(values[key] for key in COLUMNS)),
            **{**fields, "kra_pin": normalize_pin(fields["kra_pin"]),
               "period": normalize_period(fields["period"]),
               "gross_salary": normalize_salary(fields["gross_salary"])},
        )

    @staticmethod
    def _select_records(connection, *, record_id=None, include_deleted=False):
        sql = ("SELECT p.*, EXISTS(SELECT 1 FROM gateway_items i WHERE i.payroll_id = p.id) AS reserved "
               "FROM payroll_records p WHERE 1 = 1")
        parameters = ()
        if not include_deleted:
            sql += " AND p.deleted_at IS NULL"
        if record_id is not None:
            sql += " AND p.id = ?"
            parameters = (record_id,)
        return connection.execute(sql + " ORDER BY p.full_name, p.kra_pin, p.period", parameters)

    def payroll_totals(self):
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT kra_pin, status, paye FROM payroll_records WHERE deleted_at IS NULL"
            ).fetchall()
        return {
            "records": len(rows),
            "employees": len({row["kra_pin"] for row in rows}),
            "review": sum(row["status"] == "conflict" for row in rows),
            "paye": str(sum((Decimal(row["paye"]) for row in rows if row["status"] == "ready"),
                            Decimal("0.00"))),
        }

    def list_payroll_records(self):
        with closing(self._connect()) as connection:
            return [dict(row) for row in self._select_records(connection)]

    def get_payroll_record(self, record_id: int):
        with closing(self._connect()) as connection:
            row = self._select_records(connection, record_id=record_id).fetchone()
            return dict(row) if row else None

    def create_payroll_record(self, values: dict):
        row = self._clean_manual(values)
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute("SELECT id, deleted_at FROM payroll_records WHERE kra_pin = ? AND period = ?",
                                          (row.kra_pin, row.period)).fetchone()
            if existing:
                raise RecordConflict("This PIN and month already exist. Restore the deleted record if needed.")
            run_id = connection.execute("INSERT INTO runs(filename, rows_read) VALUES (?, 1)", ("Manual entry",)).lastrowid
            record_id = self._insert_payroll(connection, row, run_id)
            self._save_row(connection, run_id, row.source, "loaded", payroll_id=record_id)
            return dict(self._select_records(connection, record_id=record_id).fetchone())

    def _editable_record(self, connection, record_id: int, *, include_deleted=False):
        row = self._select_records(connection, record_id=record_id, include_deleted=include_deleted).fetchone()
        if row is None:
            raise RecordNotFound("Payroll record not found")
        if row["reserved"]:
            raise RecordConflict("This record belongs to a saved gateway batch and cannot be changed.")
        return row

    def update_payroll_record(self, record_id: int, values: dict):
        row = self._clean_manual(values)
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = self._editable_record(connection, record_id)
            if (row.kra_pin, row.period) != (existing["kra_pin"], existing["period"]):
                raise RecordConflict("PIN and pay period identify the record and cannot be edited.")
            money = asdict(calculate_payroll(row.gross_salary))
            changes = {"employee_id": row.employee_id, "full_name": row.full_name,
                       "department": row.department, "payment_date": row.payment_date,
                       **{key: str(value) for key, value in money.items()}}
            connection.execute(f"UPDATE payroll_records SET {', '.join(key + ' = ?' for key in changes)} WHERE id = ?",
                               (*changes.values(), record_id))
            return dict(self._select_records(connection, record_id=record_id).fetchone())

    def delete_payroll_record(self, record_id: int):
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            self._editable_record(connection, record_id)
            connection.execute("UPDATE payroll_records SET deleted_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?", (record_id,))

    def restore_payroll_record(self, record_id: int):
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            self._editable_record(connection, record_id, include_deleted=True)
            connection.execute("UPDATE payroll_records SET deleted_at = NULL WHERE id = ?", (record_id,))
            return dict(self._select_records(connection, record_id=record_id).fetchone())
