"""End-to-end stdio → HTTP → SQLite → OpenMM smoke test."""

import asyncio
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def exercise(env):
    params = StdioServerParameters(command="molbridge-mcp", env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert {t.name for t in (await client.list_tools()).tools} == {
            "capabilities",
            "submit",
            "status",
            "cancel",
            "recent",
            "read_table",
            "inspect_structure",
            "measure_geometry",
        }

        async def call(name, **args):
            response = await client.call_tool(name, args)
            assert not response.isError, response.content
            return response.structuredContent

        assert "openmm.energy" in (await call("capabilities"))["operations"]
        job = await call(
            "submit",
            task={
                "pdb": Path("examples/gly.pdb").read_text(),
                "operation": "openmm.energy",
                "add_hydrogens": True,
            },
        )
        for _ in range(100):
            job = await call("status", job_id=job["id"], include_result=True)
            if job["status"] not in ("queued", "running"):
                break
            await asyncio.sleep(0.1)
        assert job["result"]["atoms"] == 24, job
        md = await call(
            "submit",
            task={"operation": "openmm.md", "pdb": {"job_id": job["id"]}, "steps": 5},
        )
        while md["status"] in ("running", "queued"):
            md = await call("status", job_id=md["id"], wait_s=5)
        page = await call("read_table", job_id=md["id"], table="observables", limit=2)
        assert page["next_offset"] == 2 and page["rows"][1]["step"] == "2"
        assert (await call("recent", limit=1))["jobs"][0]["id"] == md["id"]
        assert (
            await call("inspect_structure", structure={"pdb": {"job_id": job["id"]}})
        )["atoms"] == 24


@pytest.mark.native
def test_mcp(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    url = "http://127.0.0.1:" + port
    env = {"MOLBRIDGE_TOKEN": secrets.token_hex(32), "MOLBRIDGE_URL": url}
    proc = subprocess.Popen(
        ["molbridge"],
        cwd=tmp_path,
        env=os.environ
        | env
        | {
            "MOLBRIDGE_PORT": port,
            "MOLBRIDGE_MCP": "1",
            "MOLBRIDGE_HOST": "127.0.0.1",
            "MOLBRIDGE_DB": "test.db",
        },
    )
    try:
        with httpx.Client(trust_env=False) as client:
            for _ in range(100):
                try:
                    client.get(url + "/health").raise_for_status()
                    break
                except httpx.ConnectError:
                    time.sleep(0.1)
            else:
                pytest.fail("Server did not start")
            assert client.post(url + "/mcp", json={}).status_code == 401
            headers = {"Authorization": "Bearer " + env["MOLBRIDGE_TOKEN"]}
            assert (
                client.post(
                    url + "/mcp",
                    json={},
                    headers=headers | {"Origin": "https://example.org"},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    url + "/mcp", json={}, headers=headers | {"Host": "example.org"}
                ).status_code
                == 421
            )
        asyncio.run(exercise(env))
        asyncio.run(remote(url, headers))
    finally:
        proc.terminate()
        proc.wait(timeout=10)


async def remote(url, headers):
    from mcp.client.streamable_http import streamable_http_client

    async with httpx.AsyncClient(headers=headers, trust_env=False) as http:
        async with (
            streamable_http_client(url + "/mcp", http_client=http) as streams,
            ClientSession(*streams[:2]) as client,
        ):
            await client.initialize()
            assert len((await client.list_tools()).tools) == 8

            async def call(name, **args):
                response = await client.call_tool(name, args)
                assert not response.isError, response.content
                return response.structuredContent

            assert (await call("capabilities"))["streamable_mcp"]
            job = await call(
                "submit",
                task=dict(
                    operation="openmm.edit",
                    pdb=Path("tests/data/1UBQ.pdb").read_text(),
                    moves=[
                        dict(
                            kind="torsion",
                            atoms=["A:6:N", "A:6:CA", "A:6:CB", "A:6:CG"],
                            degrees=60,
                        )
                    ],
                ),
            )
            while job["status"] in ("queued", "running"):
                job = await call("status", job_id=job["id"], wait_s=2)
            assert job["status"] == "succeeded", job
            result = await call(
                "measure_geometry",
                query=dict(
                    pdb={"job_id": job["id"]},
                    measurements=[["A:6:N", "A:6:CA", "A:6:CB", "A:6:CG"]],
                ),
            )
            assert result["measurements"][0]["value"] == pytest.approx(60, abs=0.1)
