"""Run the persisted payroll pipeline from the command line."""

import argparse
import json
import sqlite3

from payroll.storage import PayrollStore


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--database", default="payroll.sqlite3")
    args = parser.parse_args()
    try:
        store = PayrollStore(args.database)
        with open(args.file, encoding="utf-8-sig", newline="") as stream:
            run = store.ingest(stream, args.file)
    except (OSError, UnicodeError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps({"run": run, "exceptions": store.get_rows(run["id"], exceptions_only=True)}, indent=2))


if __name__ == "__main__":
    main()
