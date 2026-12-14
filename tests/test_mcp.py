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
        asyncio.run(exercise(env))
    finally:
        proc.terminate()
        proc.wait(timeout=10)
