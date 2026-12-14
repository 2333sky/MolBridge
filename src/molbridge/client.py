"""Remote Python client. Requires httpx only, no native engines."""

import hashlib
import os
import tempfile
import time
from pathlib import Path
from uuid import UUID, uuid4

import httpx


class Client:
    def __init__(self, url=None, token=None):
        self.http = httpx.Client(
            base_url=(
                url or os.getenv("MOLBRIDGE_URL", "http://127.0.0.1:8787")
            ).rstrip("/")
            + "/v1/",
            headers={
                "Authorization": "Bearer " + (token or os.environ["MOLBRIDGE_TOKEN"])
            },
            timeout=35,
            trust_env=False,
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.http.close()

    def inspect(self, pdb):
        return self.http.post("inspect", json={"pdb": pdb}).raise_for_status().json()

    def submit(self, task, key=None):
        headers = {"Idempotency-Key": key or uuid4().hex}
        for attempt in range(2):
            try:
                return (
                    self.http.post("jobs", json=task, headers=headers)
                    .raise_for_status()
                    .json()
                )
            except httpx.TransportError:
                if attempt:
                    raise

    def status(self, job_id, wait_s=0, include_result=False):
        return (
            self.http.get(
                "jobs/" + UUID(job_id).hex,
                params=dict(wait_s=wait_s, include_result=include_result),
            )
            .raise_for_status()
            .json()
        )

    def cancel(self, job_id):
        return self.http.delete("jobs/" + UUID(job_id).hex).raise_for_status().json()

    def preview(self, job_id):
        response = self.http.get("jobs/" + UUID(job_id).hex + "/preview.pdb")
        if response.status_code == 404:
            return None
        return response.raise_for_status().text

    def wait(self, job_id, timeout=900, on_update=None):
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            job = self.status(job_id, wait_s=min(20, int(remaining)))
            if on_update:
                on_update(job)
            if job["status"] == "succeeded":
                return job
            if job["status"] in {"failed", "cancelled"}:
                raise RuntimeError(f"{job_id}: {job['error'] or job['status']}")
            if remaining < 1:
                time.sleep(0.1)
        raise TimeoutError(f"Job {job_id} may still be running")

    def download(self, job_id, name, destination):
        """Stream to a sibling temporary file. Replace destination only after verification."""
        job_id = UUID(job_id).hex
        info = self.status(job_id)["artifacts"][name]
        path = Path(destination)
        with tempfile.NamedTemporaryFile(
            dir=path.parent, delete_on_close=False
        ) as temp:
            digest = hashlib.sha256()
            with self.http.stream("GET", f"jobs/{job_id}/artifacts/{name}") as response:
                response.raise_for_status()
                for block in response.iter_bytes():
                    digest.update(block)
                    temp.write(block)
            if digest.hexdigest() != info["sha256"] or temp.tell() != info["bytes"]:
                raise ValueError("Artifact integrity failure")
            temp.close()
            os.replace(temp.name, path)
        return path
