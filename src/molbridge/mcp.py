"""Run on the client machine. All computations stay on the remote host."""

import os
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP

from .models import Task

server = FastMCP("MolBridge")


async def request(method, path, **kwargs):
    async with httpx.AsyncClient(
        base_url=os.environ["MOLBRIDGE_URL"].rstrip("/"),
        headers={"Authorization": "Bearer " + os.environ["MOLBRIDGE_TOKEN"]},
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
async def submit(task: Task) -> dict[str, object]:
    """Queue one computation with inline PDB text. Returns a job id. Check capabilities first."""
    return await request("POST", "jobs", json=task.model_dump())


@server.tool()
async def status(job_id: UUID, include_result: bool = False) -> dict[str, object]:
    """Poll a job. Request the potentially large PDB and scores only after success."""
    return await request(
        "GET", "jobs/" + job_id.hex, params={"include_result": include_result}
    )


@server.tool()
async def cancel(job_id: UUID) -> dict[str, object]:
    """Cancel a queued or running calculation. Terminal results are retained."""
    return await request("DELETE", "jobs/" + job_id.hex)


def main():
    server.run(transport="stdio")
