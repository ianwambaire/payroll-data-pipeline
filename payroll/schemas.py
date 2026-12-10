"""Explicit JSON contracts for the API and generated OpenAPI documentation."""

from typing import Literal

from pydantic import BaseModel


class RunResponse(BaseModel):
    id: int
    filename: str
    created_at: str
    rows_read: int
    loaded: int
    already_present: int
    rejected: int
    duplicates_dropped: int
    conflicts: int


class ExceptionRow(BaseModel):
    run_id: int
    line_number: int
    outcome: Literal["rejected", "conflict"]
    original_values: list[str]
    reasons: list[str]
    payroll_id: int | None


class ExceptionsResponse(BaseModel):
    run_id: int
    exceptions: list[ExceptionRow]


class MonthlyPayroll(BaseModel):
    period: str
    gross_salary: str
    nssf: str
    shif: str
    housing_levy: str
    taxable_pay: str
    tax_before_relief: str
    paye: str


class EmployeeSummaryResponse(BaseModel):
    kra_pin: str
    months: list[MonthlyPayroll]


class GatewayRecord(BaseModel):
    kra_pin: str
    period: str
    paye: str


class GatewayPayload(BaseModel):
    records: list[GatewayRecord]


class GatewayItem(BaseModel):
    position: int
    payroll_id: int
    state: Literal["pending", "accepted", "rejected"]
    reason: str | None


class BatchResponse(BaseModel):
    id: str
    idempotency_key: str
    run_id: int
    gateway_url: str
    payload: GatewayPayload
    state: Literal["pending", "complete", "failed", "blocked"]
    attempts: int
    next_attempt_at: float
    last_status: int | None
    last_error: str | None
    response_body: str | None
    receipt: str | None
    items: list[GatewayItem]


class SubmissionsResponse(BaseModel):
    run_id: int
    batches: list[BatchResponse]
