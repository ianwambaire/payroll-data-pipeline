"""Durable batches and their per-record outcomes, separate from payroll imports."""

import json
import uuid
from contextlib import closing

from payroll.storage import PayrollStore


BATCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS gateway_batches (
    id TEXT PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    gateway_url TEXT NOT NULL,
    payload TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending', 'complete', 'failed', 'blocked')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL NOT NULL DEFAULT 0,
    lease_token TEXT,
    lease_until REAL NOT NULL DEFAULT 0,
    last_status INTEGER,
    last_error TEXT,
    response_body TEXT,
    receipt TEXT
);
CREATE TABLE IF NOT EXISTS gateway_items (
    batch_id TEXT NOT NULL REFERENCES gateway_batches(id),
    position INTEGER NOT NULL,
    payroll_id INTEGER NOT NULL UNIQUE REFERENCES payroll_records(id),
    state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending', 'accepted', 'rejected')),
    reason TEXT,
    PRIMARY KEY(batch_id, position)
);
"""


class SubmissionStore(PayrollStore):
    def __init__(self, database):
        super().__init__(database)
        with closing(self._connect()) as connection:
            connection.executescript(BATCH_SCHEMA)

    def prepare_batches(self, run_id: int, gateway_url: str, batch_size: int) -> None:
        """Reserve each payroll record once, including records loaded in older runs."""
        if not 1 <= batch_size <= 1000:
            raise ValueError("batch_size must be between 1 and 1000")
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT id FROM runs WHERE id = ?", (run_id,)).fetchone() is None:
                raise LookupError("Run not found")
            rows = connection.execute(
                "SELECT DISTINCT p.id, p.kra_pin, p.period, p.paye FROM payroll_records p "
                "JOIN run_rows r ON r.payroll_id = p.id "
                "WHERE r.run_id = ? AND p.status = 'ready' AND p.deleted_at IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM gateway_items i WHERE i.payroll_id = p.id) ORDER BY p.id",
                (run_id,),
            ).fetchall()
            for start in range(0, len(rows), batch_size):
                group = rows[start:start + batch_size]
                batch_id = str(uuid.uuid4())  # Also the immutable Idempotency-Key.
                payload = json.dumps({"records": [
                    {"kra_pin": row["kra_pin"], "period": row["period"], "paye": row["paye"]}
                    for row in group
                ]}, sort_keys=True, separators=(",", ":"))
                connection.execute(
                    "INSERT INTO gateway_batches(id, run_id, gateway_url, payload) VALUES (?, ?, ?, ?)",
                    (batch_id, run_id, gateway_url, payload),
                )
                connection.executemany(
                    "INSERT INTO gateway_items(batch_id, position, payroll_id) VALUES (?, ?, ?)",
                    [(batch_id, index, row["id"]) for index, row in enumerate(group)],
                )

    def batches_for_run(self, run_id: int) -> list[dict]:
        with closing(self._connect()) as connection:
            ids = [row["id"] for row in connection.execute(
                "SELECT DISTINCT b.rowid, b.id FROM gateway_batches b "
                "JOIN gateway_items i ON i.batch_id = b.id "
                "JOIN run_rows r ON r.payroll_id = i.payroll_id WHERE r.run_id = ? ORDER BY b.rowid",
                (run_id,),
            )]
        return [self.get_batch(batch_id) for batch_id in ids]

    def get_batch(self, batch_id: str) -> dict | None:
        with closing(self._connect()) as connection:
            batch = connection.execute("SELECT * FROM gateway_batches WHERE id = ?", (batch_id,)).fetchone()
            if batch is None:
                return None
            result = dict(batch)
            result.pop("lease_token")
            result.pop("lease_until")
            result["idempotency_key"] = result["id"]
            result["payload"] = json.loads(result["payload"])
            result["items"] = [dict(row) for row in connection.execute(
                "SELECT position, payroll_id, state, reason FROM gateway_items WHERE batch_id = ? ORDER BY position",
                (batch_id,),
            )]
            return result

    def claim(self, batch_id: str, now: float, max_attempts: int, lease_seconds: float = 60) -> dict | None:
        """Commit an attempt before network I/O; a lease prevents concurrent sends."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            batch = connection.execute("SELECT * FROM gateway_batches WHERE id = ?", (batch_id,)).fetchone()
            if batch is None or batch["state"] != "pending" or batch["lease_until"] > now:
                return None
            if batch["attempts"] >= max_attempts:
                connection.execute(
                    "UPDATE gateway_batches SET state = 'failed', last_error = ? WHERE id = ?",
                    ("Attempt budget exhausted; reconcile any uncertain gateway outcome manually", batch_id),
                )
                return None
            if batch["next_attempt_at"] > now:
                return None
            conflict = connection.execute(
                "SELECT 1 FROM gateway_items i JOIN payroll_records p ON p.id = i.payroll_id "
                "WHERE i.batch_id = ? AND p.status != 'ready' LIMIT 1", (batch_id,),
            ).fetchone()
            if conflict:
                connection.execute(
                    "UPDATE gateway_batches SET state = 'blocked', last_error = ? WHERE id = ?",
                    ("A reserved payroll record now has a salary conflict; batch requires review", batch_id),
                )
                return None
            token = str(uuid.uuid4())
            connection.execute(
                "UPDATE gateway_batches SET attempts = attempts + 1, lease_token = ?, lease_until = ? WHERE id = ?",
                (token, now + lease_seconds, batch_id),
            )
            return {**dict(batch), "attempts": batch["attempts"] + 1, "lease_token": token}

    def record_failure(self, batch: dict, *, status: int | None, body: str | None,
                       error: str, retry: bool, next_attempt_at: float) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "UPDATE gateway_batches SET state = ?, last_status = ?, response_body = ?, last_error = ?, "
                "next_attempt_at = ?, lease_token = NULL, lease_until = 0 WHERE id = ? AND lease_token = ?",
                ("pending" if retry else "failed", status, body, error, next_attempt_at,
                 batch["id"], batch["lease_token"]),
            )

    def record_success(self, batch: dict, body: str, result: dict) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            updated = connection.execute(
                "UPDATE gateway_batches SET state = 'complete', receipt = ?, response_body = ?, "
                "last_status = 200, last_error = NULL, next_attempt_at = 0, lease_token = NULL, lease_until = 0 "
                "WHERE id = ? AND lease_token = ?",
                (result["receipt"], body, batch["id"], batch["lease_token"]),
            )
            if updated.rowcount != 1:
                return  # A stale worker cannot overwrite a newer attempt.
            connection.execute("UPDATE gateway_items SET state = 'accepted', reason = NULL WHERE batch_id = ?", (batch["id"],))
            for rejection in result["rejected"]:
                connection.execute(
                    "UPDATE gateway_items SET state = 'rejected', reason = ? WHERE batch_id = ? AND position = ?",
                    (rejection["reason"], batch["id"], rejection["index"]),
                )
