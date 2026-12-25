"""Run the browser tests against a disposable database."""
import tempfile
from pathlib import Path

import uvicorn

from payroll.api import create_app
from payroll.seed import sample
from payroll.storage import PayrollStore

with tempfile.TemporaryDirectory() as directory:
    database = Path(directory) / "browser.sqlite3"
    PayrollStore(database).ingest(sample(), "Generated payroll")
    uvicorn.run(create_app(database), host="127.0.0.1", port=8000)
