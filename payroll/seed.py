"""Create a standalone demo database using the normal CSV import pipeline."""

import argparse
import csv
import io
from pathlib import Path

from payroll.cleaning import COLUMNS
from payroll.storage import PayrollStore


def sample() -> io.StringIO:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(COLUMNS)
    for number in range(1, 5001):
        month = (number - 1) % 12 + 1
        period = f"2026-{month:02d}"
        writer.writerow([
            f"E{number:04d}", f"Employee {number:04d}", f"A{number:09d}B",
            period, 30000 + number * 10, ("Finance", "IT", "Operations")[number % 3],
            f"{period}-25",
        ])
    stream.seek(0)
    return stream


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("search-demo.sqlite3"))
    args = parser.parse_args()
    try:
        args.database.touch(exist_ok=False)
    except FileExistsError:
        parser.error("Database already exists. Choose a new filename with --database.")
    run = PayrollStore(args.database).ingest(sample(), "Generated payroll")
    print(f"{args.database}: {run['loaded']} records loaded, run {run['id']}")


if __name__ == "__main__":
    main()
