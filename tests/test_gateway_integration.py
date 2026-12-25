"""Real loopback HTTP tests against the supplied, unmodified mock gateway."""

import json
import sqlite3
from contextlib import closing
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

import mock_gateway
from payroll.gateway import SubmissionService, send_batch
from payroll.submission_store import SubmissionStore
from tests.test_cleaning import make_csv, row


class GatewayIntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "integration.sqlite3"
        self.store = SubmissionStore(self.database)
        # Each test owns a fresh gateway state and an OS-assigned port.
        for name, value in (("STORE", {}), ("RECEIPTS", {}), ("SEEN_NEW", [0]), ("FAILED_ONCE", set())):
            self.enterContext(patch.object(mock_gateway, name, value))
        self.responses = []
        responses = self.responses
        class Handler(mock_gateway.H):
            def _send(self, code, obj, extra=None):
                responses.append(code)
                return super()._send(code, obj, extra)
        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.gateway_url = f"http://127.0.0.1:{server.server_port}"

    def test_full_sample_real_retries_receipts_and_idempotent_replay(self):
        sample = Path(__file__).resolve().parents[1] / "payroll_sample.csv"
        with sample.open(encoding="utf-8-sig", newline="") as stream:
            run = self.store.ingest(stream, sample.name)
        service = SubmissionService(self.store, self.gateway_url)
        report = service.submit_run(run["id"], batch_size=10)
        batches = report["batches"]
        self.assertEqual(len(batches), 5)
        self.assertEqual(sum(batch["attempts"] for batch in batches), 7)
        self.assertEqual(self.responses.count(503), 1)
        self.assertEqual(self.responses.count(429), 1)
        self.assertTrue(all(batch["state"] == "complete" for batch in batches))
        self.assertEqual(sum(len(batch["items"]) for batch in batches), 47)
        self.assertTrue(all(item["state"] == "accepted" for batch in batches for item in batch["items"]))
        for batch in batches:
            with urlopen(self.gateway_url + "/v1/receipts/" + batch["receipt"], timeout=5) as response:
                self.assertEqual(json.load(response), json.loads(batch["response_body"]))
        requests_before = len(self.responses)
        self.assertEqual(service.submit_run(run["id"]), report)
        self.assertEqual(len(self.responses), requests_before)
        batch = batches[0]
        replay = send_batch(self.gateway_url, batch["idempotency_key"], json.dumps(batch["payload"]))
        self.assertEqual(replay.headers["x-idempotent-replay"], "true")
        self.assertEqual(json.loads(replay.body), json.loads(batch["response_body"]))
        self.assertEqual(len(mock_gateway.RECEIPTS), 5)

    def test_gateway_record_rejection_is_saved_with_receipt(self):
        run = self.store.ingest(make_csv([row()]), "one.csv")
        # Inject bad stored PAYE solely to exercise the gateway's rejection path.
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute("UPDATE payroll_records SET paye = '-1'")
        batch = SubmissionService(self.store, self.gateway_url).submit_run(run["id"])["batches"][0]
        self.assertEqual(batch["state"], "complete")
        self.assertIsNotNone(batch["receipt"])
        self.assertEqual(batch["items"][0]["state"], "rejected")
        self.assertIn("paye", batch["items"][0]["reason"])
        self.assertEqual(json.loads(batch["response_body"])["accepted"], 0)


if __name__ == "__main__":
    unittest.main()
