"""HTTP adapter for the existing pipeline; calculations stay outside routes."""

import io
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Path as PathParameter, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from payroll.cleaning import normalize_pin
from payroll.schemas import BatchResponse, EmployeeSummaryResponse, ExceptionsResponse, PayrollInput, PayrollRecord, RunResponse, SubmissionsResponse
from payroll.gateway import SubmissionService
from payroll.records import RecordConflict, RecordNotFound, RecordStore

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
RunId = Annotated[int, PathParameter(gt=0)]
logger = logging.getLogger(__name__)


def create_app(database: str | Path | None = None, *, max_upload_bytes: int = MAX_UPLOAD_BYTES) -> FastAPI:
    """Inject a database path for tests; initialize storage only at startup."""
    if max_upload_bytes <= 0:
        raise ValueError("max_upload_bytes must be positive")
    database_path = database if database is not None else os.environ.get("PAYROLL_DATABASE", "payroll.sqlite3")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = RecordStore(database_path)
        app.state.submissions = SubmissionService(
            app.state.store, os.environ.get("PAYROLL_GATEWAY_URL", "http://127.0.0.1:8099")
        )
        yield

    app = FastAPI(title="Payroll Pipeline API", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, error: sqlite3.Error):
        logger.error("Database operation failed", exc_info=(type(error), error, error.__traceback__))
        return JSONResponse(status_code=503, content={"detail": "Database unavailable; retry later"})

    @app.post("/runs", response_model=RunResponse, status_code=201)
    def upload_payroll(request: Request, response: Response, file: Annotated[UploadFile, File()]):
        """Clean, calculate, and store a UTF-8 CSV synchronously as one run.

        Invalid individual rows are recorded in a successful run. An invalid
        file structure or encoding fails the request without creating a run.
        """
        try:
            contents = file.file.read(max_upload_bytes + 1)
            if len(contents) > max_upload_bytes:
                raise HTTPException(status_code=413, detail=f"CSV exceeds {max_upload_bytes} bytes")
            try:
                text = contents.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise HTTPException(status_code=400, detail="CSV must use UTF-8 encoding") from error
            # Metadata only: never write to a path supplied by the client.
            filename = (file.filename or "upload.csv").replace("\\", "/").rsplit("/", 1)[-1] or "upload.csv"
            try:
                run = request.app.state.store.ingest(io.StringIO(text, newline=""), filename)
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        finally:
            file.file.close()
        response.headers["Location"] = f"/runs/{run['id']}"
        return run

    @app.get("/runs/{run_id}", response_model=RunResponse)
    def get_run(run_id: RunId, request: Request):
        run = request.app.state.store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    @app.get("/runs/{run_id}/exceptions", response_model=ExceptionsResponse)
    def get_exceptions(run_id: RunId, request: Request):
        store = request.app.state.store
        if store.get_run(run_id) is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return {"run_id": run_id, "exceptions": store.get_rows(run_id, exceptions_only=True)}

    @app.get("/employees/{pin}/summary", response_model=EmployeeSummaryResponse)
    def employee_summary(pin: str, request: Request):
        try:
            normalized = normalize_pin(pin)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {"kra_pin": normalized, "months": request.app.state.store.employee_summary(normalized)}

    @app.get("/payroll-totals")
    def payroll_totals(request: Request):
        return request.app.state.store.payroll_totals()

    @app.get("/payroll-records", response_model=list[PayrollRecord])
    def list_payroll_records(request: Request):
        return request.app.state.store.list_payroll_records()

    @app.exception_handler(RecordConflict)
    async def record_conflict(request: Request, error: RecordConflict):
        return JSONResponse(status_code=409, content={"detail": str(error)})

    @app.exception_handler(RecordNotFound)
    async def missing_record(request: Request, error: RecordNotFound):
        return JSONResponse(status_code=404, content={"detail": str(error)})

    @app.get("/payroll-records/{record_id}", response_model=PayrollRecord)
    def get_record(record_id: RunId, request: Request):
        record = request.app.state.store.get_payroll_record(record_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Payroll record not found")
        return record

    @app.post("/payroll-records", response_model=PayrollRecord, status_code=201)
    def create_record(data: PayrollInput, request: Request):
        try:
            return request.app.state.store.create_payroll_record(data.model_dump())
        except RecordConflict:
            raise
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.put("/payroll-records/{record_id}", response_model=PayrollRecord)
    def update_record(record_id: RunId, data: PayrollInput, request: Request):
        try:
            return request.app.state.store.update_payroll_record(record_id, data.model_dump())
        except RecordConflict:
            raise
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.delete("/payroll-records/{record_id}", status_code=204)
    def delete_record(record_id: RunId, request: Request):
        request.app.state.store.delete_payroll_record(record_id)
        return Response(status_code=204)

    @app.post("/payroll-records/{record_id}/restore", response_model=PayrollRecord)
    def restore_record(record_id: RunId, request: Request):
        return request.app.state.store.restore_payroll_record(record_id)

    @app.post("/runs/{run_id}/submit", response_model=SubmissionsResponse)
    def submit_run(run_id: RunId, request: Request, batch_size: Annotated[int, Query(ge=1, le=1000)] = 10):
        """Create durable batches and attempt delivery; inspect each batch state."""
        try:
            return request.app.state.submissions.submit_run(run_id, batch_size)
        except LookupError as error:
            raise HTTPException(status_code=404, detail="Run not found") from error

    @app.get("/runs/{run_id}/submissions", response_model=SubmissionsResponse)
    def get_submissions(run_id: RunId, request: Request):
        try:
            return request.app.state.submissions.report(run_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail="Run not found") from error

    @app.get("/batches/{batch_id}", response_model=BatchResponse)
    def get_batch(batch_id: str, request: Request):
        batch = request.app.state.store.get_batch(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="Batch not found")
        return batch

    return app


app = create_app()
