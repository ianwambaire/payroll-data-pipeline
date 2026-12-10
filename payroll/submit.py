"""Submit a stored run or inspect its saved gateway outcomes."""

import argparse
import json
import os
import sqlite3

from payroll.gateway import SubmissionService
from payroll.submission_store import SubmissionStore


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=int)
    parser.add_argument("--database", default=os.environ.get("PAYROLL_DATABASE", "payroll.sqlite3"))
    parser.add_argument("--gateway-url", default=os.environ.get("PAYROLL_GATEWAY_URL", "http://127.0.0.1:8099"))
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    try:
        service = SubmissionService(SubmissionStore(args.database), args.gateway_url)
        report = service.report(args.run_id) if args.report_only else service.submit_run(args.run_id, args.batch_size)
    except (ValueError, LookupError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
