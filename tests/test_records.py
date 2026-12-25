"""Stage-two manual payroll operations through the HTTP API."""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from payroll.api import create_app
from tests.test_cleaning import make_csv, row


class RecordTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app(Path(directory.name) / "records.sqlite3")
        self.client = self.enterContext(TestClient(self.app))
        self.data = {
            "employee_id": "E900", "full_name": "Test Employee", "kra_pin": "a123456789b",
            "period": "Aug 2026", "gross_salary": "KES 30,000", "department": "Finance", "payment_date": "2026-08-31",
        }

    def create(self, **changes):
        return self.client.post("/payroll-records", json={**self.data, **changes})

    def test_create_edit_delete_and_restore_preserve_history(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.text)
        record = response.json()
        url = f"/payroll-records/{record['id']}"
        self.assertEqual((record["kra_pin"], record["period"], record["paye"]), ("A123456789B", "2026-08", "731.25"))
        updated = self.client.put(url, json={**self.data, "gross_salary": "85000", "department": "IT"})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual((updated.json()["paye"], updated.json()["department"]), ("15503.60", "IT"))
        self.assertEqual(self.client.get(url).json(), updated.json())
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get("/payroll-records").json(), [])
        self.assertEqual(self.client.get("/employees/A123456789B/summary").json()["months"], [])
        run = self.client.get(f"/runs/{record['first_run_id']}").json()
        self.assertEqual(run["loaded"], 1)
        self.assertEqual(self.app.state.store.get_rows(run["id"])[0]["original_values"][4], "KES 30,000")
        restored = self.client.post(url + "/restore")
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.json(), updated.json())

    def test_duplicate_create_and_invalid_values_leave_records_unchanged(self):
        first = self.create().json()
        self.assertEqual(self.create().status_code, 409)
        self.assertEqual(self.create(gross_salary="0").status_code, 422)
        self.assertEqual(self.create(payment_date="2026-02-30").status_code, 422)
        self.assertEqual(self.create(full_name="   ").status_code, 422)
        url = f"/payroll-records/{first['id']}"
        self.assertEqual(self.client.put(url, json={**self.data, "period": "2026-09"}).status_code, 409)
        self.assertEqual(self.client.get("/payroll-records").json(), [first])

    def test_batch_reservation_blocks_changes_and_deleted_records_are_never_reserved(self):
        first = self.create().json()
        second = self.create(kra_pin="P123456789C").json()
        store = self.app.state.store
        store.prepare_batches(first["first_run_id"], "http://127.0.0.1:8099", 10)
        url = f"/payroll-records/{first['id']}"
        self.assertTrue(self.client.get(url).json()["reserved"])
        self.assertEqual(self.client.put(url, json={**self.data, "gross_salary": "85000"}).status_code, 409)
        self.assertEqual(self.client.delete(url).status_code, 409)
        self.assertEqual(self.client.delete(f"/payroll-records/{second['id']}").status_code, 204)
        store.prepare_batches(second["first_run_id"], "http://127.0.0.1:8099", 10)
        self.assertEqual(store.batches_for_run(second["first_run_id"]), [])

    def test_reimport_does_not_resurrect_deleted_record(self):
        first = self.create().json()
        self.client.delete(f"/payroll-records/{first['id']}")
        csv = make_csv([row("30000", pin="A123456789B", period="2026-08")]).getvalue()
        response = self.client.post("/runs", files={"file": ("again.csv", csv.encode(), "text/csv")})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["conflicts"], 1)
        self.assertEqual(self.client.get("/payroll-records").json(), [])

    def test_totals_count_unique_employees_and_exclude_conflicted_paye(self):
        self.create()
        second = self.create(period="2026-09").json()
        self.assertEqual(self.client.get("/payroll-totals").json(), {
            "records": 2, "employees": 1, "review": 0, "paye": "1462.50",
        })
        self.client.delete(f"/payroll-records/{second['id']}")
        csv = make_csv([row("31000")]).getvalue()
        self.client.post("/runs", files={"file": ("changed.csv", csv.encode(), "text/csv")})
        self.assertEqual(self.client.get("/payroll-totals").json(), {
            "records": 1, "employees": 1, "review": 1, "paye": "0.00",
        })

    def test_missing_record_returns_404(self):
        self.assertEqual(self.client.get("/payroll-records/999").status_code, 404)
        self.assertEqual(self.client.put("/payroll-records/999", json=self.data).status_code, 404)
        self.assertEqual(self.client.delete("/payroll-records/999").status_code, 404)
