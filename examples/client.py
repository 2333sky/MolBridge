"""A minimal HTTP client. Run from repository root, with credentials in env."""

import json
import os
import sys
import time
from pathlib import Path

import httpx


def compute(task, timeout=900):
    with httpx.Client(
        base_url=os.environ.get("MOLBRIDGE_URL", "http://127.0.0.1:8787"),
        headers={"Authorization": "Bearer " + os.environ["MOLBRIDGE_TOKEN"]},
        timeout=30,
        trust_env=False,
    ) as client:
        response = client.post("/v1/jobs", json=task)
        response.raise_for_status()
        key = response.json()["id"]
        print(f"Job {key}", file=sys.stderr)
        path = f"/v1/jobs/{key}"
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            response = client.get(path)
            response.raise_for_status()
            job = response.json()
            if job["status"] == "succeeded":
                response = client.get(path, params={"include_result": True})
                response.raise_for_status()
                return response.json()
            if job["status"] in ("failed", "cancelled"):
                raise RuntimeError(job["error"] or job["status"])
            time.sleep(1)
        raise TimeoutError(f"Job {key} may still be running")


if __name__ == "__main__":
    pdb = Path(sys.argv[1] if len(sys.argv) > 1 else "examples/gly.pdb").read_text()
    job = compute({"operation": "openmm.minimize", "pdb": pdb, "add_hydrogens": True})
    print(json.dumps(job, indent=2))
