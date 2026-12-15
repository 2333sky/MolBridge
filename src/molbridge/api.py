import asyncio
import csv
import os
import secrets
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from importlib.metadata import version
from itertools import islice
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.routing import Route
from starlette.staticfiles import StaticFiles

from .geometry import geometry
from .inspection import inspect_pdb
from .models import Geometry, ModelingInput, Table, Task, schema
from .queue import Conflict, Queue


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
        positive("WORKERS", 1),
        positive("RECYCLE", 24),
        positive("ARTIFACT_MIB", 4096),
    )
    app.state.queue = q
    runner = asyncio.create_task(q.run())
    app.state.runner = runner
    try:
        async with AsyncExitStack() as stack:
            app.state.mcp = None
            if os.getenv("MOLBRIDGE_MCP") == "1":
                from .mcp import create_server

                server = create_server(app)
                app.state.mcp = server.streamable_http_app()
                await stack.enter_async_context(server.session_manager.run())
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


app = FastAPI(title="MolBridge", version=version("molbridge"), lifespan=lifespan)


class RemoteMCP:
    async def __call__(self, scope, receive, send):
        request = Request(scope)
        remote = request.app.state.mcp
        if remote is None:
            response = Response(status_code=404)
        else:
            credentials = await HTTPBearer(auto_error=False)(request)
            try:
                await authorize(request, credentials)
            except HTTPException as exc:
                response = Response(status_code=exc.status_code, headers=exc.headers)
            else:
                return await remote(scope, receive, send)
        await response(scope, receive, send)


app.router.routes.append(Route("/mcp", RemoteMCP()))
Store = Annotated[Queue, Depends(authorize)]


@app.middleware("http")
async def limit_body(request: Request, call_next):
    if request.method == "POST" and request.url.path != "/mcp":
        size = request.headers.get("content-length", "")
        limit = positive("REQUEST_BYTES", 2000000)
        if (
            not size.isdigit()
            or len(size) > 9
            or int(size) > limit
            or "transfer-encoding" in request.headers
        ):
            return JSONResponse({"detail": f"Require Content-Length <= {limit}"}, 413)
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
        "version": app.version,
        "engines": q.engines,
        "amber_topologies": bool(os.getenv("MOLBRIDGE_AMBER_DIR")),
        "streamable_mcp": os.getenv("MOLBRIDGE_MCP") == "1",
        "operations": [
            op
            for op in schema.json_schema()["discriminator"]["mapping"]
            if op.split(".")[0] in q.engines
        ],
        "timeout_s": q.timeout,
        "capacity": q.limit,
        "in_flight": q.depth(),
        "artifact_bytes": q.stored_bytes(),
        "artifact_budget_bytes": q.budget,
        "workers": len(q.workers),
        "platform": os.getenv("OPENMM_PLATFORM", "CPU"),
        "tmol_device": os.getenv("TMOL_DEVICE", "cpu"),
        "limits": {
            "pdb_bytes": 1000000,
            "tmol_cif_bytes": 5242880,
            "request_bytes": positive("REQUEST_BYTES", 2000000),
            "atoms": 10000,
            "trajectory_mib": 256,
            "frames": 5000,
        },
        "retention_s": q.retention,
    }


@app.post("/v1/geometry")
async def measure(query: Geometry, q: Store):
    try:
        return geometry(q.resolve(query))
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)[:200]) from exc


@app.post("/v1/inspect")
async def inspect(structure: ModelingInput, q: Store):
    try:
        text = q.resolve(structure).pdb
        if structure.format == "cif":
            from .cif import read_cif
            from .inspection import inspect_records

            residues, mapping = read_cif(text)
            return inspect_records(residues) | {"mapping": mapping}
        return inspect_pdb(text)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, "Ambiguous or invalid structure") from exc


@app.get("/v1/jobs/{job_id}/preview.pdb")
async def preview(job_id: str, q: Store):
    if q.get(job_id)["status"] not in ("running", "succeeded"):
        raise KeyError
    try:
        data = (q.root / job_id / "preview.pdb").read_bytes()
    except FileNotFoundError:
        raise KeyError from None
    return Response(
        data, media_type="chemical/x-pdb", headers={"Cache-Control": "no-store"}
    )


@app.post("/v1/jobs", status_code=202)
async def submit(
    task: Task,
    q: Store,
    idempotency_key: Annotated[
        str | None, Header(pattern=r"^[A-Za-z0-9._-]{1,128}$")
    ] = None,
):
    if task.operation.split(".")[0] not in q.engines:
        raise HTTPException(503, "Engine not installed")
    try:
        return q.submit(task, idempotency_key)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, "Referenced PDB is not a supported input") from exc
    except OverflowError:
        raise HTTPException(429, "Queue full", headers={"Retry-After": "5"})


@app.get("/v1/jobs")
async def recent(q: Store, limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return {"jobs": q.recent(limit)}


@app.get("/v1/jobs/{job_id}/tables/{table}")
async def table_page(
    job_id: str,
    table: Table,
    q: Store,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    with q.artifact(job_id, table + ".csv").open(newline="") as f:
        rows = list(islice(csv.DictReader(f), offset, offset + limit + 1))
    return {
        "rows": rows[:limit],
        "next_offset": offset + limit if len(rows) > limit else None,
    }


@app.get("/v1/jobs/{job_id}/artifacts/{name}")
async def artifact(job_id: str, name: str, q: Store):
    path = q.artifact(job_id, name)
    digest = q.get(job_id)["artifacts"][name]["sha256"]
    return FileResponse(
        path,
        filename=name,
        headers={"ETag": f'"{digest}"', "Cache-Control": "private, no-store"},
    )


@app.get("/v1/jobs/{job_id}")
async def status(
    job_id: str,
    q: Store,
    include_result: bool = False,
    wait_s: Annotated[int, Query(ge=0, le=20)] = 0,
):
    await q.wait(job_id, wait_s)
    return q.get(job_id, include_result)


@app.delete("/v1/jobs/{job_id}")
async def cancel(job_id: str, q: Store):
    return q.cancel(job_id)


# Only expose an explicitly configured build directory. All /v1 routes
# continue to require the same bearer token as headless deployments.
if studio_dir := os.getenv("MOLBRIDGE_STUDIO_DIR"):
    app.mount("/studio", StaticFiles(directory=studio_dir, html=True), name="studio")


def main():
    uvicorn.run(
        app, host=os.getenv("MOLBRIDGE_HOST", "127.0.0.1"), port=positive("PORT", 8787)
    )
