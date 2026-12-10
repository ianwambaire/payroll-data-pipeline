import json
import tempfile
import unittest
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

from payroll.gateway import GatewayResponse, SubmissionService, retry_delay, validate_receipt
from payroll.submission_store import SubmissionStore
from payroll.storage import PayrollStore
from tests.test_cleaning import make_csv, row


class FakeClock:
    def __init__(self):
        self.now = 1700000000.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def success(payload, *, rejected=None):
    rejected = rejected or []
    return GatewayResponse(200, {}, json.dumps({
        "accepted": len(json.loads(payload)["records"]) - len(rejected),
        "rejected": rejected, "receipt": "RCPT-00001",
    }))


class GatewayTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "gateway.sqlite3"
        # Start with the milestone-3 schema to verify an existing database upgrades safely.
        self.run = PayrollStore(self.database).ingest(make_csv([row()]), "payroll.csv")
        self.store = SubmissionStore(self.database)
        self.clock = FakeClock()
        self.calls = []

    def service(self, transport=None, **kwargs):
        def default_transport(url, key, payload):
            self.calls.append((url, key, payload))
            return success(payload)
        return SubmissionService(self.store, transport=transport or default_transport,
                                 clock=self.clock, sleep=self.clock.sleep, **kwargs)

    def test_receipt_and_item_outcomes_survive_restart(self):
        service = self.service()
        batch = service.submit_run(self.run["id"])["batches"][0]
        self.assertEqual((batch["state"], batch["attempts"], batch["receipt"]), ("complete", 1, "RCPT-00001"))
        self.assertEqual(batch["items"][0]["state"], "accepted")
        self.assertEqual(batch["payload"]["records"][0]["paye"], "731.25")
        reopened = SubmissionStore(self.database)
        self.assertEqual(reopened.get_batch(batch["id"]), batch)
        self.assertEqual(service.submit_run(self.run["id"])["batches"][0], batch)
        self.assertEqual(len(self.calls), 1)

    def test_second_import_reuses_completed_batch_even_with_different_batch_size(self):
        service = self.service()
        first = service.submit_run(self.run["id"])["batches"]
        second_run = self.store.ingest(make_csv([row()]), "again.csv")
        self.assertEqual(service.submit_run(second_run["id"], batch_size=1)["batches"], first)
        self.assertEqual(len(self.calls), 1)

    def test_503_and_429_retry_with_identical_key_and_payload(self):
        def transport(url, key, payload):
            self.calls.append((key, payload))
            if len(self.calls) == 1:
                return GatewayResponse(503, {}, "unavailable")
            if len(self.calls) == 2:
                return GatewayResponse(429, {"retry-after": "2"}, "slow down")
            return success(payload)
        batch = self.service(transport).submit_run(self.run["id"])["batches"][0]
        self.assertEqual(batch["state"], "complete")
        self.assertEqual(batch["attempts"], 3)
        self.assertEqual(self.clock.sleeps, [0.5, 2])
        self.assertEqual(len(set(self.calls)), 1)

    def test_transport_timeout_after_remote_acceptance_replays_same_key(self):
        remote = {}
        def transport(url, key, payload):
            self.calls.append((key, payload))
            if key not in remote:
                remote[key] = success(payload)
                raise TimeoutError("response lost after acceptance")
            return remote[key]
        batch = self.service(transport).submit_run(self.run["id"])["batches"][0]
        self.assertEqual(batch["state"], "complete")
        self.assertEqual(len(remote), 1)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0], self.calls[1])

    def test_retry_budget_is_persisted_and_exhaustion_is_terminal(self):
        def transport(url, key, payload):
            self.calls.append(key)
            return GatewayResponse(503, {}, "unavailable")
        service = self.service(transport)
        batch = service.submit_run(self.run["id"])["batches"][0]
        self.assertEqual((batch["state"], batch["attempts"]), ("failed", 4))
        self.assertEqual(batch["response_body"], "unavailable")
        service.submit_run(self.run["id"])
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(len(set(self.calls)), 1)

    def test_terminal_400_is_not_retried(self):
        def transport(url, key, payload):
            self.calls.append(key)
            return GatewayResponse(400, {}, '{"error":"bad batch"}')
        batch = self.service(transport).submit_run(self.run["id"])["batches"][0]
        self.assertEqual((batch["state"], batch["attempts"], batch["last_status"]), ("failed", 1, 400))
        self.assertEqual(self.clock.sleeps, [])

    def test_long_retry_after_is_deferred_and_respected_after_restart(self):
        def transport(url, key, payload):
            self.calls.append((url, key, payload))
            if len(self.calls) == 1:
                return GatewayResponse(429, {"retry-after": "120"}, "slow down")
            return success(payload)
        service = self.service(transport)
        batch = service.submit_run(self.run["id"])["batches"][0]
        self.assertEqual(batch["state"], "pending")
        self.assertEqual(batch["next_attempt_at"], self.clock.now + 120)
        self.assertEqual(self.clock.sleeps, [])
        reopened = SubmissionService(SubmissionStore(self.database), "http://other.example", transport=transport,
                                     clock=self.clock, sleep=self.clock.sleep)
        reopened.submit_run(self.run["id"])
        self.assertEqual(len(self.calls), 1)
        self.clock.now += 120
        report = reopened.submit_run(self.run["id"])
        self.assertEqual(report["batches"][0]["state"], "complete")
        self.assertEqual(self.calls[0], self.calls[1])  # Includes original gateway URL.

    def test_per_record_gateway_rejection_maps_to_payroll_record(self):
        self.run = self.store.ingest(make_csv([row(), row(pin="P123456789C")]), "two.csv")
        def transport(url, key, payload):
            return success(payload, rejected=[{"index": 1, "reason": "employee requires review"}])
        service = self.service(transport)
        batch = service.submit_run(self.run["id"])["batches"][0]
        self.assertEqual(batch["state"], "complete")
        self.assertEqual([item["state"] for item in batch["items"]], ["accepted", "rejected"])
        self.assertEqual(batch["items"][1]["reason"], "employee requires review")
        self.assertIsNotNone(batch["items"][1]["payroll_id"])
        self.assertEqual(json.loads(batch["response_body"])["accepted"], 1)

    def test_malformed_200_is_not_mistaken_for_acceptance(self):
        def transport(url, key, payload):
            self.calls.append(key)
            if len(self.calls) == 1:
                return GatewayResponse(200, {}, '{"receipt":"R1","accepted":999,"rejected":[]}')
            return success(payload)
        batch = self.service(transport).submit_run(self.run["id"])["batches"][0]
        self.assertEqual((batch["state"], batch["attempts"]), ("complete", 2))
        self.assertEqual(self.calls[0], self.calls[1])

    def test_crash_after_remote_acceptance_recovers_after_lease_expiry(self):
        class ProcessCrash(BaseException):
            pass
        remote = {}
        def transport(url, key, payload):
            if key not in remote:
                remote[key] = success(payload)
                raise ProcessCrash()
            return remote[key]
        with self.assertRaises(ProcessCrash):
            self.service(transport).submit_run(self.run["id"])
        batch = self.store.batches_for_run(self.run["id"])[0]
        self.assertEqual(batch["attempts"], 1)
        reopened = self.service(transport)
        self.assertEqual(reopened.submit_run(self.run["id"])["batches"][0]["attempts"], 1)
        self.clock.now += 60
        recovered = reopened.submit_run(self.run["id"])["batches"][0]
        self.assertEqual((recovered["state"], recovered["attempts"]), ("complete", 2))
        self.assertEqual(len(remote), 1)

    def test_active_lease_prevents_concurrent_delivery(self):
        service = self.service()
        self.store.prepare_batches(self.run["id"], service.gateway_url, 10)
        batch = self.store.batches_for_run(self.run["id"])[0]
        self.store.claim(batch["id"], self.clock(), 4)
        service.submit_run(self.run["id"])
        self.assertEqual(self.calls, [])

    def test_stale_worker_cannot_overwrite_newer_receipt(self):
        self.store.prepare_batches(self.run["id"], "http://127.0.0.1:8099", 10)
        batch_id = self.store.batches_for_run(self.run["id"])[0]["id"]
        old = self.store.claim(batch_id, self.clock(), 4)
        self.clock.now += 60
        new = self.store.claim(batch_id, self.clock(), 4)
        response = success(new["payload"])
        self.store.record_success(new, response.body, json.loads(response.body))
        self.store.record_failure(old, status=503, body="old", error="old", retry=True, next_attempt_at=0)
        self.assertEqual(self.store.get_batch(batch_id)["state"], "complete")

    def test_conflict_after_batch_creation_blocks_entire_unsent_batch(self):
        service = self.service()
        self.store.prepare_batches(self.run["id"], service.gateway_url, 10)
        self.store.ingest(make_csv([row("31000")]), "changed.csv")
        batch = service.submit_run(self.run["id"])["batches"][0]
        self.assertEqual((batch["state"], batch["attempts"]), ("blocked", 0))
        self.assertEqual(self.calls, [])

    def test_new_conflicts_and_rejected_rows_never_get_batches(self):
        run = self.store.ingest(make_csv([row("bad", pin="P123456789C"),
                                        row("31000", pin="A987654321C"),
                                        row("32000", pin="A987654321C")]), "exceptions.csv")
        self.assertEqual(self.service().submit_run(run["id"])["batches"], [])
        self.assertEqual(self.calls, [])

    def test_unknown_run_and_invalid_batch_size(self):
        with self.assertRaises(LookupError):
            self.service().submit_run(999)
        with self.assertRaises(ValueError):
            self.service().submit_run(self.run["id"], 0)


class ProtocolTests(unittest.TestCase):
    def test_retry_after_formats_and_fallback(self):
        now = 1700000000.0
        date = format_datetime(datetime.fromtimestamp(now + 10, timezone.utc), usegmt=True)
        self.assertEqual(retry_delay(date, 1, now), 10)
        self.assertEqual(retry_delay("3", 1, now), 3)
        self.assertEqual(retry_delay("0", 1, now), 0.5)
        for header in (None, "invalid", "-5", "1.5"):
            with self.subTest(header=header):
                self.assertEqual(retry_delay(header, 3, now), 2)

    def test_invalid_receipts_are_rejected(self):
        invalid = ["not json", "[]", "null", '{"receipt":"R"}',
                   '{"receipt":"R","accepted":true,"rejected":[]}',
                   '{"receipt":"R","accepted":1,"rejected":[]}',
                   '{"receipt":"R","accepted":0,"rejected":[{"index":2,"reason":"bad"}]}',
                   '{"receipt":"R","accepted":0,"rejected":[{"index":0,"reason":"bad"},{"index":0,"reason":"bad"}]}']
        for body in invalid:
            with self.subTest(body=body), self.assertRaises(ValueError):
                validate_receipt(body, 2)
