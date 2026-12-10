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
