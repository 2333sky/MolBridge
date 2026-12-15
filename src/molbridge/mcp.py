"""Identical tools for a local stdio adapter and authenticated Streamable HTTP."""

import os
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .models import Geometry, ModelingInput, Table, Task


def create_server(app=None):
    transport = httpx.ASGITransport(app=app) if app else None
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    hosts.extend(
        h.strip() for h in os.getenv("MOLBRIDGE_MCP_HOSTS", "").split(",") if h.strip()
    )
    server = FastMCP(
        "MolBridge",
        stateless_http=True,
        json_response=True,
        max_request_body_size=2_000_000,
        transport_security=TransportSecuritySettings(
            allowed_hosts=hosts, allowed_origins=[]
        ),
    )

    async def request(method, path, **kwargs):
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://molbridge"
            if app
            else os.environ["MOLBRIDGE_URL"].rstrip("/"),
            headers={
                "Authorization": "Bearer "
                + (app.state.token if app else os.environ["MOLBRIDGE_TOKEN"])
            },
            timeout=30,
            trust_env=False,
        ) as client:
            response = await client.request(method, "/v1/" + path, **kwargs)
            if response.is_error:
                raise ValueError(f"HTTP {response.status_code}: {response.text[:500]}")
            return response.json()

    @server.tool()
    async def capabilities() -> dict[str, object]:
        """List installed engines, versions, supported operations and queue limits."""
        return await request("GET", "capabilities")

    @server.tool()
    async def inspect_structure(structure: ModelingInput) -> dict[str, object]:
        """Check PDB or mmCIF chain counts, missing backbone atoms and suspect peptide bonds without edits."""
        return await request("POST", "inspect", json=structure.model_dump())

    @server.tool()
    async def submit(
        task: Task, idempotency_key: str | None = None
    ) -> dict[str, object]:
        """Queue inline PDB or TMOL mmCIF (format=cif), reuse a final PDB via pdb={job_id: ...}, or use parent_job_id for MD resume and zero-based openmm.frame snapshots."""
        return await request(
            "POST",
            "jobs",
            json=task.model_dump(),
            headers={"Idempotency-Key": idempotency_key} if idempotency_key else {},
        )

    @server.tool()
    async def status(
        job_id: UUID, include_result: bool = False, wait_s: int = 0
    ) -> dict[str, object]:
        """Wait up to 20 seconds for change. Default returns summary and artifact hashes without large arrays."""
        return await request(
            "GET",
            "jobs/" + job_id.hex,
            params={"include_result": include_result, "wait_s": wait_s},
        )

    @server.tool()
    async def cancel(job_id: UUID) -> dict[str, object]:
        """Cancel a queued or running calculation. Terminal results are retained."""
        return await request("DELETE", "jobs/" + job_id.hex)

    @server.tool()
    async def read_table(
        job_id: UUID, table: Table, offset: int = 0, limit: int = 20
    ) -> dict[str, object]:
        """Read up to 100 rows as CSV field strings. Use next_offset to continue. See status for available CSV files."""
        return await request(
            "GET",
            f"jobs/{job_id.hex}/tables/{table}",
            params={"offset": offset, "limit": limit},
        )

    @server.tool()
    async def recent(limit: int = 20) -> dict[str, object]:
        """Recover job IDs from the shared queue, newest first (1–100)."""
        return await request("GET", "jobs", params={"limit": limit})

    @server.tool()
    async def measure_geometry(query: Geometry) -> dict[str, object]:
        """Measure distances (Å), angles, signed dihedrals (degrees) and nearby atoms by chain:number:atom without queuing."""
        return await request("POST", "geometry", json=query.model_dump())

    return server


def main():
    create_server().run(transport="stdio")
