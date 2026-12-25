import io
import sqlite3
from contextlib import closing
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from payroll.storage import PayrollStore
from tests.test_cleaning import make_csv, row


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "test.sqlite3"
        self.store = PayrollStore(self.database)

    def ingest_sample(self):
        sample = Path(__file__).resolve().parents[1] / "payroll_sample.csv"
        with sample.open(encoding="utf-8-sig", newline="") as stream:
            return self.store.ingest(stream, sample.name)

    def query(self, sql):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            return connection.execute(sql).fetchall()

    def assert_reconciles(self, run):
        self.assertEqual(run["rows_read"], sum(run[key] for key in (
            "loaded", "already_present", "rejected", "duplicates_dropped", "conflicts")))
        self.assertEqual(run["rows_read"], len(self.store.get_rows(run["id"])))

    def test_same_sample_twice_preserves_records_and_audits_both_runs(self):
        first = self.ingest_sample()
        second = self.ingest_sample()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["loaded"], 47)
        self.assertEqual(first["already_present"], 0)
        self.assertEqual(second["loaded"], 0)
        self.assertEqual(second["already_present"], 47)
        self.assertEqual(self.query("SELECT count(*) FROM payroll_records"), [(47,)])
        for run in (first, second):
            self.assertEqual((run["rejected"], run["duplicates_dropped"], run["conflicts"]), (11, 2, 4))
            self.assertEqual(len(self.store.get_rows(run["id"], exceptions_only=True)), 15)
            self.assert_reconciles(run)
        self.assertEqual(self.store.get_run(first["id"]), first)

    def test_data_survives_reopening_and_money_is_exact_text(self):
        run = self.store.ingest(make_csv([row("85000")]), "payroll.csv")
        reopened = PayrollStore(self.database)
        summary = reopened.employee_summary(" a123456789b ")
        self.assertEqual(summary[0]["paye"], "15503.60")
        self.assertEqual(summary[0]["taxable_pay"], "77067.50")
        self.assertEqual(reopened.get_run(run["id"]), run)
        self.assertEqual(self.query("SELECT typeof(paye), typeof(gross_salary) FROM payroll_records"), [("text", "text")])

    def test_database_uniqueness_constraint_protects_pin_and_period(self):
        self.store.ingest(make_csv([row()]), "first.csv")
        with closing(sqlite3.connect(self.database)) as connection, connection:
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO payroll_records (kra_pin, period, employee_id, full_name, department, payment_date, "
                    "gross_salary, nssf, shif, housing_levy, taxable_pay, tax_before_relief, paye, first_run_id, first_line_number) "
                    "SELECT kra_pin, period, employee_id, full_name, department, payment_date, gross_salary, "
                    "nssf, shif, housing_levy, taxable_pay, tax_before_relief, paye, first_run_id, first_line_number "
                    "FROM payroll_records"
                )

    def test_cross_file_salary_conflict_blocks_original_and_all_incoming_repeats(self):
        first = self.store.ingest(make_csv([row()]), "first.csv")
        run = self.store.ingest(make_csv([row("31000"), row("31000.00")]), "changed.csv")
        self.assertEqual(run["conflicts"], 2)
        self.assertEqual(run["loaded"], 0)
        self.assertEqual(run["duplicates_dropped"], 0)
        self.assertEqual(self.query("SELECT gross_salary, status FROM payroll_records"), [("30000", "conflict")])
        self.assertEqual(self.store.employee_summary("A123456789B"), [])
        exceptions = self.store.get_rows(run["id"], exceptions_only=True)
        self.assertEqual([issue["line_number"] for issue in exceptions], [2, 3])
        self.assertIn(f"original run {first['id']}, line 2", exceptions[0]["reasons"][0])
        self.assert_reconciles(run)
        # Sending the original salary again must not silently clear the conflict.
        retry = self.store.ingest(make_csv([row()]), "original-again.csv")
        self.assertEqual(retry["conflicts"], 1)

    def test_conflict_within_later_file_also_blocks_older_record(self):
        self.store.ingest(make_csv([row()]), "first.csv")
        run = self.store.ingest(make_csv([row(), row("32000")]), "conflict.csv")
        self.assertEqual(run["conflicts"], 2)
        self.assertEqual(self.query("SELECT status FROM payroll_records"), [("conflict",)])
        self.assertEqual(self.store.employee_summary("A123456789B"), [])

    def test_bad_csv_does_not_create_a_run(self):
        with self.assertRaises(ValueError):
            self.store.ingest(io.StringIO("invalid,header\n"), "bad.csv")
        self.assertEqual(self.query("SELECT count(*) FROM runs"), [(0,)])

    def test_failure_mid_run_rolls_back_records_audit_and_conflict_flags(self):
        self.store.ingest(make_csv([row()]), "first.csv")
        with patch("payroll.storage.calculate_payroll", side_effect=RuntimeError("simulated failure")):
            with self.assertRaises(RuntimeError):
                self.store.ingest(make_csv([row("31000"), row(pin="P123456789C")]), "failed.csv")
        self.assertEqual(self.query("SELECT count(*) FROM runs"), [(1,)])
        self.assertEqual(self.query("SELECT count(*) FROM run_rows"), [(1,)])
        self.assertEqual(self.query("SELECT status FROM payroll_records"), [("ready",)])

    def test_every_source_row_is_saved_with_original_values_and_reasons(self):
        original = row("bad", pin="bad")
        run = self.store.ingest(make_csv([original]), "bad-values.csv")
        issue = self.store.get_rows(run["id"], exceptions_only=True)[0]
        self.assertEqual(issue["original_values"], original)
        self.assertEqual(len(issue["reasons"]), 2)
        self.assertEqual(issue["line_number"], 2)
        self.assert_reconciles(run)

    def test_empty_run_and_unknown_queries(self):
        run = self.store.ingest(make_csv([]), "empty.csv")
        self.assert_reconciles(run)
        self.assertIsNone(self.store.get_run(999))
        self.assertEqual(self.store.get_rows(999), [])
        self.assertEqual(self.store.employee_summary("P123456789C"), [])

    def test_employee_months_are_sorted(self):
        self.store.ingest(make_csv([row(period="2026-10"), row(period="2026-08")]), "months.csv")
        self.assertEqual([entry["period"] for entry in self.store.employee_summary("A123456789B")],
                         ["2026-08", "2026-10"])

    def test_concurrent_imports_insert_only_one_record(self):
        def ingest():
            return self.store.ingest(make_csv([row()]), "concurrent.csv")

        with ThreadPoolExecutor(max_workers=2) as executor:
            runs = list(executor.map(lambda _: ingest(), range(2)))
        self.assertEqual(sorted(run["loaded"] for run in runs), [0, 1])
        self.assertEqual(sorted(run["already_present"] for run in runs), [0, 1])
        self.assertEqual(self.query("SELECT count(*) FROM payroll_records"), [(1,)])
        for run in runs:
            self.assert_reconciles(run)


if __name__ == "__main__":
    unittest.main()
