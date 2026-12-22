"""Explicit JSON contracts for the API and generated OpenAPI documentation."""

from typing import Literal

from pydantic import BaseModel, Field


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


class PayrollRecord(MonthlyPayroll):
    id: int
    employee_id: str
    full_name: str
    kra_pin: str
    department: str
    payment_date: str
    status: Literal["ready", "conflict"]
    first_run_id: int
    first_line_number: int
    reserved: bool = False


class PayrollInput(BaseModel):
    employee_id: str = Field(min_length=1, max_length=100)
    full_name: str = Field(min_length=1, max_length=200)
    kra_pin: str = Field(min_length=1, max_length=64)
    period: str = Field(min_length=1, max_length=64)
    gross_salary: str = Field(min_length=1, max_length=64)
    department: str = Field(min_length=1, max_length=100)
    payment_date: str = Field(min_length=1, max_length=32)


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
