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

    def inspect(self, pdb, *, format="pdb"):
        return (
            self.http.post("inspect", json={"pdb": pdb, "format": format})
            .raise_for_status()
            .json()
        )

    def geometry(self, pdb, **query):
        return (
            self.http.post("geometry", json=dict(pdb=pdb, **query))
            .raise_for_status()
            .json()
        )

    def table(self, job_id, name, offset=0, limit=20):
        if not name.isidentifier():
            raise ValueError("Invalid table name")
        return (
            self.http.get(
                f"jobs/{UUID(job_id).hex}/tables/{name}",
                params=dict(offset=offset, limit=limit),
            )
            .raise_for_status()
            .json()
        )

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


class Editor:
    """Single-client edit history. Each successful step can also serve as a branch point."""

    def __init__(self, client, pdb, *, format="pdb"):
        if format not in {"pdb", "cif"}:
            raise ValueError("Unsupported input format")
        self._original_format = format
        self.client = client
        self._history = [pdb]
        self._index = 0

    @property
    def current(self):
        return self._history[self._index]

    @property
    def format(self):
        if isinstance(self.current, dict):
            return "cif" if self.current.get("artifact", "").endswith(".cif") else "pdb"
        return self._original_format

    def measure(self, **query):
        if self.format == "cif":
            raise ValueError("Geometry requires PDB input")
        return self.client.geometry(self.current, **query)

    def apply(self, operation="openmm.edit", *, timeout=900, on_update=None, **options):
        if operation in ("openmm.resume", "openmm.frame", "tmol.batch_score"):
            raise ValueError("Editor requires a single-structure task")
        if self.format == "cif":
            if not operation.startswith("tmol."):
                raise ValueError("mmCIF requires a TMOL operation")
            options["format"] = "cif"
        job = self.client.submit(dict(operation=operation, pdb=self.current, **options))
        done = self.client.wait(job["id"], timeout=timeout, on_update=on_update)
        if operation == "tmol.score":
            return done
        ref = {"job_id": done["id"]}
        if "final.cif" in done["artifacts"]:
            ref["artifact"] = "final.cif"
        elif "final.pdb" not in done["artifacts"]:
            raise ValueError("No editable output")
        if (
            self._index == 0
            and isinstance(self.current, str)
            and f"original.{self.format}" in done["artifacts"]
        ):
            self._history[0] = {
                "job_id": done["id"],
                "artifact": f"original.{self.format}",
            }
        self._history[self._index + 1 :] = [ref]
        self._index += 1
        return done

    def undo(self):
        if self._index == 0:
            raise IndexError("No earlier revision")
        self._index -= 1
        return self.current

    def redo(self):
        if self._index + 1 >= len(self._history):
            raise IndexError("No later revision")
        self._index += 1
        return self.current
