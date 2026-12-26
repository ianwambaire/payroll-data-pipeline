"""Public workspace with a fresh, fictional database per server process."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.staticfiles import StaticFiles

from payroll.api import create_app
from payroll.seed import sample
from payroll.storage import PayrollStore


def create_demo(database: Path) -> Starlette:
    api = create_app(database)

    @api.middleware("http")
    async def workspace_only(request, call_next):
        path = request.scope["path"].removeprefix(request.scope["root_path"])
        if path in {"/payroll-records", "/payroll-totals", "/runs"} or path.startswith("/payroll-records/"):
            return await call_next(request)
        return PlainTextResponse("Not available in the demo", status_code=404)

    @asynccontextmanager
    async def lifespan(app):
        PayrollStore(database).ingest(sample(), "Generated payroll")
        async with api.router.lifespan_context(api):
            yield

    app = Starlette(lifespan=lifespan)
    app.mount("/api", api)
    app.mount("/", StaticFiles(directory="frontend/dist", html=True))
    return app


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        uvicorn.run(create_demo(Path(directory) / "demo.sqlite3"), host="0.0.0.0",
                    port=int(os.environ.get("PORT", "8000")))
