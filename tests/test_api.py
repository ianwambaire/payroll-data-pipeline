import sqlite3
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from payroll.api import create_app
from payroll.gateway import GatewayResponse
from tests.test_cleaning import make_csv, row


class ApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "api.sqlite3"
        self.app = create_app(self.database)
        self.client = self.enterContext(TestClient(self.app))

    def upload(self, contents=None, filename="payroll.csv"):
        if contents is None:
            contents = make_csv([row()]).getvalue().encode()
        return self.client.post("/runs", files={"file": (filename, contents, "text/csv")})

    def test_upload_and_retrieve_sample_run_and_exceptions(self):
        sample = Path(__file__).resolve().parents[1] / "payroll_sample.csv"
        response = self.upload(sample.read_bytes())
        self.assertEqual(response.status_code, 201, response.text)
        run = response.json()
        self.assertEqual((run["rows_read"], run["loaded"], run["rejected"],
                          run["duplicates_dropped"], run["conflicts"]), (64, 47, 11, 2, 4))
        self.assertEqual(response.headers["location"], f"/runs/{run['id']}")
        self.assertEqual(self.client.get(response.headers["location"]).json(), run)
        issues = self.client.get(f"/runs/{run['id']}/exceptions")
        self.assertEqual(issues.status_code, 200)
        exceptions = issues.json()["exceptions"]
        self.assertEqual(len(exceptions), 15)
        self.assertEqual([issue["line_number"] for issue in exceptions],
                         [4, 7, 10, 24, 27, 32, 37, 40, 42, 46, 49, 52, 54, 64, 65])
        self.assertEqual(exceptions[0]["original_values"][2], "A12345678")
        self.assertTrue(all(issue["reasons"] for issue in exceptions))

    def test_repeated_upload_is_safe(self):
        first = self.upload().json()
        second = self.upload().json()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual((first["loaded"], second["loaded"], second["already_present"]), (1, 0, 1))
        summary = self.client.get("/employees/A123456789B/summary").json()
        self.assertEqual(len(summary["months"]), 1)

    def test_payroll_record_list_reflects_saved_records(self):
        self.assertEqual(self.client.get("/payroll-records").json(), [])
        self.upload()
        self.upload()
        response = self.client.get("/payroll-records")
        self.assertEqual(response.status_code, 200)
        records = response.json()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["kra_pin"], "A123456789B")
        self.assertEqual(records[0]["paye"], "731.25")
        self.assertEqual(records[0]["status"], "ready")

    def test_employee_summary_has_sorted_months_and_string_money(self):
        self.upload(make_csv([row("85000", period="2026-10"), row("30000")]).getvalue().encode())
        response = self.client.get("/employees/a123456789b/summary")
        self.assertEqual(response.status_code, 200)
        summary = response.json()
        self.assertEqual(summary["kra_pin"], "A123456789B")
        self.assertEqual([month["period"] for month in summary["months"]], ["2026-08", "2026-10"])
        self.assertEqual([month["paye"] for month in summary["months"]], ["731.25", "15503.60"])

    def test_conflicted_records_are_not_in_summary(self):
        self.upload()
        run = self.upload(make_csv([row("31000")]).getvalue().encode()).json()
        self.assertEqual(run["conflicts"], 1)
        self.assertEqual(self.client.get("/employees/A123456789B/summary").json()["months"], [])

    def test_unknown_run_is_404_for_both_endpoints(self):
        for path in ("/runs/999", "/runs/999/exceptions"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json(), {"detail": "Run not found"})

    def test_invalid_ids_and_pins_are_422(self):
        for path in ("/runs/0", "/runs/-1", "/runs/nope", "/runs/0/exceptions", "/employees/bad/summary"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 422)

    def test_unknown_valid_employee_returns_empty_months(self):
        response = self.client.get("/employees/P123456789C/summary")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"kra_pin": "P123456789C", "months": []})

    def test_missing_upload_is_422(self):
        self.assertEqual(self.client.post("/runs").status_code, 422)

    def test_bad_files_are_400_and_do_not_create_runs(self):
        for contents in (b"", b"wrong,headers\n", b"\xff\xfe", make_csv([]).getvalue().encode() + b'"unterminated'):
            with self.subTest(contents=contents):
                self.assertEqual(self.upload(contents).status_code, 400)
                self.assertIsNone(self.app.state.store.get_run(1))

    def test_invalid_rows_are_saved_as_exceptions_not_file_errors(self):
        response = self.upload(make_csv([row("bad", pin="bad")]).getvalue().encode())
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["rejected"], 1)
        issues = self.client.get(f"/runs/{response.json()['id']}/exceptions").json()["exceptions"]
        self.assertEqual(len(issues[0]["reasons"]), 2)

    def test_upload_limit_is_413_without_a_run(self):
        app = create_app(self.database, max_upload_bytes=10)
        with TestClient(app) as client:
            response = client.post("/runs", files={"file": ("big.csv", b"x" * 11, "text/csv")})
        self.assertEqual(response.status_code, 413)
        self.assertIsNone(self.app.state.store.get_run(1))

    def test_bom_and_untrusted_filename(self):
        response = self.upload(b"\xef\xbb\xbf" + make_csv([row()]).getvalue().encode(), "../../payroll.csv")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["filename"], "payroll.csv")

    def test_header_only_upload_has_no_exceptions(self):
        response = self.upload(make_csv([]).getvalue().encode())
        self.assertEqual(response.status_code, 201)
        run_id = response.json()["id"]
        self.assertEqual(response.json()["rows_read"], 0)
        self.assertEqual(self.client.get(f"/runs/{run_id}/exceptions").json(), {"run_id": run_id, "exceptions": []})

    def test_database_errors_return_generic_503(self):
        with patch.object(self.app.state.store, "get_run", side_effect=sqlite3.OperationalError("private database path")):
            with self.assertLogs("payroll.api", level="ERROR"):
                response = self.client.get("/runs/1")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.text)

    def test_openapi_describes_required_routes(self):
        schema = self.client.get("/openapi.json").json()
        for path in ("/runs", "/runs/{run_id}", "/runs/{run_id}/exceptions", "/employees/{pin}/summary"):
            self.assertIn(path, schema["paths"])

    def test_submit_report_and_batch_receipt_endpoints(self):
        run_id = self.upload().json()["id"]
        self.assertEqual(self.client.get(f"/runs/{run_id}/submissions").json(), {"run_id": run_id, "batches": []})
        def transport(url, key, payload):
            return GatewayResponse(200, {}, json.dumps({"accepted": 1, "rejected": [], "receipt": "RCPT-001"}))
        with patch.object(self.app.state.submissions, "transport", side_effect=transport) as sender:
            response = self.client.post(f"/runs/{run_id}/submit?batch_size=10")
            self.assertEqual(response.status_code, 200, response.text)
            batch = response.json()["batches"][0]
            self.assertEqual((batch["state"], batch["receipt"]), ("complete", "RCPT-001"))
            self.assertEqual(batch["items"][0]["state"], "accepted")
            self.assertEqual(self.client.get(f"/batches/{batch['id']}").json(), batch)
            self.assertEqual(self.client.get(f"/runs/{run_id}/submissions").json(), response.json())
            self.client.post(f"/runs/{run_id}/submit")
            self.assertEqual(sender.call_count, 1)

    def test_submission_unknown_ids_and_invalid_batch_sizes(self):
        for method, path in (("post", "/runs/999/submit"), ("get", "/runs/999/submissions"),
                             ("get", "/batches/missing")):
            with self.subTest(path=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 404)
        run_id = self.upload().json()["id"]
        for size in ("0", "1001", "bad"):
            self.assertEqual(self.client.post(f"/runs/{run_id}/submit?batch_size={size}").status_code, 422)

    def test_gateway_failure_is_persisted_and_visible_in_api_report(self):
        run_id = self.upload().json()["id"]
        response = GatewayResponse(400, {}, '{"error":"bad batch"}')
        with patch.object(self.app.state.submissions, "transport", return_value=response):
            report = self.client.post(f"/runs/{run_id}/submit").json()
        batch = report["batches"][0]
        self.assertEqual((batch["state"], batch["last_status"], batch["attempts"]), ("failed", 400, 1))
        self.assertEqual(self.client.get(f"/runs/{run_id}/submissions").json(), report)


if __name__ == "__main__":
    unittest.main()
