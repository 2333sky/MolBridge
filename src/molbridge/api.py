import asyncio
import os
import secrets
from contextlib import asynccontextmanager, suppress
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .models import Task, schema
from .queue import Queue


def positive(name, default):
    value = int(os.getenv("MOLBRIDGE_" + name, default))
    if value < 1:
        raise ValueError(name + " must be positive")
    return value


@asynccontextmanager
async def lifespan(app):
    token = os.getenv("MOLBRIDGE_TOKEN", "")
    if len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise RuntimeError(
            "Set MOLBRIDGE_TOKEN to a random ASCII secret of at least 32 characters"
        )
    app.state.token = token
    q = Queue(
        os.getenv("MOLBRIDGE_DB", "molbridge.sqlite"),
        positive("LIMIT", 16),
        positive("TIMEOUT", 600),
        positive("RETENTION", 86400),
    )
    app.state.queue = q
    runner = asyncio.create_task(q.run())
    app.state.runner = runner
    try:
        yield
    finally:
        runner.cancel()
        with suppress(asyncio.CancelledError):
            await runner
        q.close()


async def authorize(
    request: Request,
    auth: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
):
    if not auth or not secrets.compare_digest(
        auth.credentials.encode(), request.app.state.token.encode()
    ):
        raise HTTPException(
            401, "Invalid bearer token", headers={"WWW-Authenticate": "Bearer"}
        )
    if request.app.state.runner.done():
        raise HTTPException(503, "Queue stopped")
    return request.app.state.queue


app = FastAPI(title="MolBridge", version="0.1.0", lifespan=lifespan)
Store = Annotated[Queue, Depends(authorize)]


@app.middleware("http")
async def limit_body(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if (
            not size.isdigit()
            or len(size) > 9
            or int(size) > 2_000_000
            or "transfer-encoding" in request.headers
        ):
            return JSONResponse({"detail": "Require Content-Length <= 2000000"}, 413)
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse(
        {"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()[:10]]}, 422
    )


@app.exception_handler(KeyError)
async def missing(request, exc):
    return JSONResponse({"detail": "Unknown or expired job"}, 404)


@app.get("/health")
async def health(request: Request):
    if request.app.state.runner.done():
        raise HTTPException(503)
    return {"status": "ok"}


@app.get("/v1/capabilities")
async def capabilities(q: Store):
    return {
        "engines": q.engines,
        "operations": [
            op
            for op in schema.json_schema()["discriminator"]["mapping"]
            if op.split(".")[0] in q.engines
        ],
        "timeout_s": q.timeout,
        "capacity": q.limit,
        "retention_s": q.retention,
    }


@app.post("/v1/jobs", status_code=202)
async def submit(task: Task, q: Store):
    if task.operation.split(".")[0] not in q.engines:
        raise HTTPException(503, "Engine not installed")
    try:
        return q.submit(task)
    except OverflowError:
        raise HTTPException(429, "Queue full", headers={"Retry-After": "5"})


@app.get("/v1/jobs/{job_id}")
async def status(job_id: str, q: Store, include_result: bool = False):
    return q.get(job_id, include_result)


@app.delete("/v1/jobs/{job_id}")
async def cancel(job_id: str, q: Store):
    return q.cancel(job_id)


def main():
    uvicorn.run(
        app, host=os.getenv("MOLBRIDGE_HOST", "127.0.0.1"), port=positive("PORT", 8787)
    )
