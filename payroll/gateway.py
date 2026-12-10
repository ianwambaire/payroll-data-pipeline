"""Bounded, restart-safe delivery of immutable payroll batches."""

import json
import re
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from http.client import HTTPException as HTTPProtocolError
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from payroll.submission_store import SubmissionStore


@dataclass(frozen=True)
class GatewayResponse:
    status: int
    headers: dict[str, str]
    body: str


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_batch(url: str, key: str, payload: str) -> GatewayResponse:
    request = Request(url + "/v1/returns/batch", data=payload.encode("utf-8"), method="POST",
                      headers={"Content-Type": "application/json", "Idempotency-Key": key})
    try:
        response = build_opener(NoRedirect()).open(request, timeout=10)
    except HTTPError as error:
        response = error  # Non-200 responses still have a body and headers to persist.
    with response:
        body = response.read(1024 * 1024 + 1)
        if len(body) > 1024 * 1024:
            raise OSError("Gateway response exceeded 1 MiB")
        return GatewayResponse(response.code, {k.lower(): v for k, v in response.headers.items()},
                               body.decode("utf-8", errors="replace"))


def retry_delay(header: str | None, attempt: int, now: float) -> float:
    """Honor seconds or an HTTP date; malformed/missing values use backoff."""
    backoff = min(0.5 * (2 ** (attempt - 1)), 30)
    if header is None:
        return backoff
    if re.fullmatch(r"[0-9]+", header.strip()):
        try:
            return max(backoff, min(float(header), 1e100))
        except (ValueError, OverflowError):
            return 1e100
    try:
        date = parsedate_to_datetime(header)
        if date.tzinfo is not None:
            return max(backoff, date.timestamp() - now)
    except (ValueError, TypeError, OverflowError):
        pass
    return backoff


def validate_receipt(body: str, record_count: int) -> dict:
    result = json.loads(body)
    if not isinstance(result, dict) or not isinstance(result.get("receipt"), str) or not result["receipt"].strip():
        raise ValueError("Missing gateway receipt")
    rejected = result.get("rejected")
    accepted = result.get("accepted")
    if not isinstance(rejected, list) or type(accepted) is not int or accepted < 0:
        raise ValueError("Invalid accepted/rejected counts")
    indexes = set()
    for item in rejected:
        if (not isinstance(item, dict) or type(item.get("index")) is not int
                or not 0 <= item["index"] < record_count or item["index"] in indexes
                or not isinstance(item.get("reason"), str) or not item["reason"].strip()):
            raise ValueError("Invalid gateway rejection index or reason")
        indexes.add(item["index"])
    if accepted + len(rejected) != record_count:
        raise ValueError("Gateway counts do not reconcile with batch size")
    return result


class SubmissionService:
    def __init__(self, store: SubmissionStore, gateway_url: str = "http://127.0.0.1:8099", *,
                 transport=send_batch, clock=time.time, sleep=time.sleep, max_attempts: int = 4,
                 max_inline_wait: float = 2):
        parts = urlsplit(gateway_url)
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
            raise ValueError("gateway_url must be an HTTP(S) base URL without query or fragment")
        if not 1 <= max_attempts <= 10 or not 0 <= max_inline_wait <= 30:
            raise ValueError("Invalid retry policy")
        self.store, self.gateway_url = store, gateway_url.rstrip("/")
        self.transport, self.clock, self.sleep = transport, clock, sleep
        self.max_attempts, self.max_inline_wait = max_attempts, max_inline_wait

    def submit_run(self, run_id: int, batch_size: int = 10) -> dict:
        self.store.prepare_batches(run_id, self.gateway_url, batch_size)
        for batch in self.store.batches_for_run(run_id):
            self._deliver(batch["id"])
        return self.report(run_id)

    def report(self, run_id: int) -> dict:
        if self.store.get_run(run_id) is None:
            raise LookupError("Run not found")
        return {"run_id": run_id, "batches": self.store.batches_for_run(run_id)}

    def _deliver(self, batch_id: str) -> None:
        while True:
            batch = self.store.claim(batch_id, self.clock(), self.max_attempts)
            if batch is None:
                return
            status, body, delay = None, None, retry_delay(None, batch["attempts"], self.clock())
            try:
                response = self.transport(batch["gateway_url"], batch["id"], batch["payload"])
                status, body = response.status, response.body
                if status == 200:
                    try:
                        result = validate_receipt(body, len(json.loads(batch["payload"])["records"]))
                    except (ValueError, TypeError) as error:
                        error_message, retryable = f"Invalid gateway response: {error}", True
                    else:
                        self.store.record_success(batch, body, result)
                        return
                else:
                    error_message = f"Gateway returned HTTP {status}"
                    retryable = status in (429, 502, 503, 504)
                    delay = retry_delay(response.headers.get("retry-after"), batch["attempts"], self.clock())
            except (OSError, HTTPProtocolError) as error:
                error_message, retryable = f"Gateway transport failure: {error}", True
            retry = retryable and batch["attempts"] < self.max_attempts
            self.store.record_failure(batch, status=status, body=body, error=error_message,
                                      retry=retry, next_attempt_at=self.clock() + delay if retry else 0)
            if not retry or delay > self.max_inline_wait:
                return
            self.sleep(delay)
            # An injected sleep/clock or a clock adjustment must never cause an
            # early retry; claim() rechecks the persisted deadline each time.
