"""Parse and classify a whole payroll file before any rows are stored.

Every data record belongs to exactly one category. Conflicts take precedence
over duplicates, so an earlier salary is never silently chosen as the winner.
"""

import csv
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import TextIO


COLUMNS = (
    "employee_id", "full_name", "kra_pin", "period", "gross_salary",
    "department", "payment_date",
)
MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
)}


@dataclass(frozen=True)
class SourceRow:
    line_number: int
    values: tuple[str, ...]


@dataclass(frozen=True)
class CleanRow:
    source: SourceRow
    employee_id: str
    full_name: str
    kra_pin: str
    period: str
    gross_salary: Decimal
    department: str
    payment_date: str


@dataclass(frozen=True)
class RowIssue:
    source: SourceRow
    reasons: tuple[str, ...]
    duplicate_of_line: int | None = None


@dataclass(frozen=True)
class CleaningResult:
    rows_read: int
    clean_rows: tuple[CleanRow, ...]
    rejected: tuple[RowIssue, ...]
    duplicates: tuple[RowIssue, ...]
    conflicts: tuple[RowIssue, ...]
    conflict_keys: tuple[tuple[str, str], ...] = ()

    @property
    def counts(self) -> dict[str, int]:
        # "clean" means eligible to load; database insertion happens later.
        return {
            "rows_read": self.rows_read,
            "clean": len(self.clean_rows),
            "rejected": len(self.rejected),
            "duplicates_dropped": len(self.duplicates),
            "conflicts": len(self.conflicts),
        }

    @property
    def exceptions(self) -> tuple[RowIssue, ...]:
        return tuple(sorted(self.rejected + self.conflicts,
                            key=lambda issue: issue.source.line_number))


def normalize_pin(value: str) -> str:
    pin = value.strip().upper()
    if not re.fullmatch(r"[AP][0-9]{9}[A-Z]", pin):
        raise ValueError("kra_pin must be A or P, nine digits, and a letter")
    return pin


def normalize_period(value: str) -> str:
    period = value.strip()
    match = re.fullmatch(r"2026-(0[1-9]|1[0-2])", period)
    if match:
        return period
    match = re.fullmatch(r"(0?[1-9]|1[0-2])/2026", period)
    if match:
        return f"2026-{int(match[1]):02d}"
    match = re.fullmatch(r"([A-Za-z]{3})\s+2026", period)
    if match and match[1].lower() in MONTHS:
        return f"2026-{MONTHS[match[1].lower()]:02d}"
    raise ValueError("period must be a valid month in 2026 (YYYY-MM, M/YYYY, or Mon YYYY)")


def normalize_salary(value: str) -> Decimal:
    amount = value.strip()
    if amount.upper().startswith("KES"):
        amount = amount[3:].strip()
    # Validate grouping before removing commas: 6,20 must not become 620.
    if not re.fullmatch(r"-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", amount):
        raise ValueError("gross_salary must be a number with valid optional KES prefix and comma grouping")
    salary = Decimal(amount.replace(",", ""))
    if salary <= 0:
        raise ValueError("gross_salary must be greater than zero")
    return salary


def _clean_row(source: SourceRow, headers: tuple[str, ...]) -> CleanRow | RowIssue:
    if len(source.values) != len(headers):
        return RowIssue(source, (f"expected {len(headers)} fields, found {len(source.values)}",))
    fields = {key: value.strip() for key, value in zip(headers, source.values)}
    reasons = []
    normalized = {}
    for key, normalize in (("kra_pin", normalize_pin), ("period", normalize_period),
                           ("gross_salary", normalize_salary)):
        try:
            normalized[key] = normalize(fields[key])
        except ValueError as error:
            reasons.append(str(error))
    if reasons:
        return RowIssue(source, tuple(reasons))
    return CleanRow(source=source, employee_id=fields["employee_id"],
                    full_name=fields["full_name"], department=fields["department"],
                    payment_date=fields["payment_date"], **normalized)


def clean_csv(stream: TextIO) -> CleaningResult:
    """Read a text stream opened with encoding='utf-8-sig', newline=''.

    Header and CSV syntax errors fail the file explicitly. Row-level validation
    errors are collected. Source numbers are physical starting lines, header = 1.
    """
    reader = csv.reader(stream, strict=True)
    try:
        header = next(reader, None)
        if header is None:
            raise ValueError("CSV is empty; a header is required")
        headers = tuple(value.strip().lstrip("\ufeff") for value in header)
        if len(headers) != len(COLUMNS) or set(headers) != set(COLUMNS):
            raise ValueError("CSV header must contain each required column exactly once: " + ", ".join(COLUMNS))
        groups: dict[tuple[str, str], list[CleanRow]] = {}
        rejected = []
        rows_read = 0
        while True:
            line_number = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            rows_read += 1
            row = _clean_row(SourceRow(line_number, tuple(values)), headers)
            if isinstance(row, RowIssue):
                rejected.append(row)
            else:
                groups.setdefault((row.kra_pin, row.period), []).append(row)
    except csv.Error as error:
        raise ValueError(f"Invalid CSV near physical line {reader.line_num}: {error}") from error

    clean, duplicates, conflicts, conflict_keys = [], [], [], []
    for (pin, period), rows in groups.items():
        if len({row.gross_salary for row in rows}) > 1:
            conflict_keys.append((pin, period))
            lines = ", ".join(str(row.source.line_number) for row in rows)
            reason = f"conflicting gross salaries for {pin} / {period}; review lines {lines}"
            conflicts.extend(RowIssue(row.source, (reason,)) for row in rows)
        else:
            clean.append(rows[0])
            duplicates.extend(RowIssue(row.source, (
                f"duplicate PIN and period with identical salary; kept line {rows[0].source.line_number}",
            ), duplicate_of_line=rows[0].source.line_number) for row in rows[1:])
    return CleaningResult(rows_read, tuple(clean), tuple(rejected), tuple(duplicates),
                          tuple(sorted(conflicts, key=lambda issue: issue.source.line_number)),
                          tuple(conflict_keys))


def main() -> None:
    """Print an inspectable cleaning report without changing any source files."""
    import argparse
    import json
    from dataclasses import asdict

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="UTF-8 payroll CSV to inspect")
    args = parser.parse_args()
    try:
        with open(args.file, encoding="utf-8-sig", newline="") as stream:
            result = clean_csv(stream)
    except (OSError, UnicodeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({
        "counts": result.counts,
        "rejected": [asdict(issue) for issue in result.rejected],
        "conflicts": [asdict(issue) for issue in result.conflicts],
        "duplicates": [asdict(issue) for issue in result.duplicates],
    }, indent=2))


if __name__ == "__main__":
    main()
