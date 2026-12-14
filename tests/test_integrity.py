import hashlib
import json
import sqlite3
import time
from pathlib import Path

import httpx
import pytest

from molbridge.client import Client
from molbridge.models import schema
from molbridge.queue import Conflict, Queue


def test_migration_and_retention(tmp_path):
    path = str(tmp_path / "q.db")
    legacy = sqlite3.connect(path)
    legacy.execute("""CREATE TABLE jobs(
          id TEXT PRIMARY KEY, status TEXT, operation TEXT, options TEXT, input_sha256 TEXT,
          created REAL, started REAL, finished REAL, engine_version TEXT,
          payload TEXT, result TEXT, error TEXT)""")
    legacy.execute(
        """INSERT INTO jobs(id,status,result,options) VALUES ('old','succeeded','{"energy":1}','{}')"""
    )
    legacy.commit()
    legacy.close()
    queue = Queue(path, 3, 10, 5)
    try:
        assert queue.get("old", True)["result"] == {"energy": 1}
        pdb = Path("tests/data/1CRN.pdb").read_text()
        parent = queue.submit(
            schema.validate_python(dict(operation="openmm.md", pdb=pdb, steps=10))
        )["id"]
        folder = queue.root / parent
        folder.mkdir()
        (folder / "final.pdb").write_text("changed")
        manifest = {
            "restart.chk": {"sha256": "1" * 64},
            "final.pdb": {"sha256": hashlib.sha256(pdb.encode()).hexdigest()},
        }
        queue.db.execute(
            "UPDATE jobs SET status='succeeded',finished=?,artifacts=? WHERE id=?",
            (time.time() - 8, json.dumps(manifest), parent),
        )
        with pytest.raises(Conflict):
            queue.submit(
                schema.validate_python(
                    dict(operation="tmol.score", pdb={"job_id": parent})
                )
            )
        child = queue.submit(
            schema.validate_python(
                dict(operation="openmm.resume", parent_job_id=parent, steps=10)
            )
        )
        queue.expire()
        assert folder.exists()
        queue.cancel(child["id"])
        queue.expire()
        assert not folder.exists()
        with pytest.raises(KeyError):
            queue.get(parent)
    finally:
        queue.close()


def test_client_integrity(tmp_path):
    destination = tmp_path / "result"
    destination.write_bytes(b"existing")

    def response(request):
        if request.url.path.endswith("/final.pdb"):
            return httpx.Response(200, content=b"wrong")
        return httpx.Response(
            200, json={"artifacts": {"final.pdb": {"bytes": 5, "sha256": "a" * 64}}}
        )

    with Client(token="test") as client:
        client.http.close()
        client.http = httpx.Client(
            transport=httpx.MockTransport(response), base_url="https://example.org/v1/"
        )
        with pytest.raises(ValueError, match="integrity"):
            client.download("a" * 32, "final.pdb", destination)
    assert list(tmp_path.iterdir()) == [destination]
    assert destination.read_bytes() == b"existing"


@pytest.mark.native
def test_alignment_uses_proper_rotation():
    import numpy as np

    from molbridge.openmm_engine import aligned_ca

    ref = np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]])
    ref -= ref.mean(0)
    rotated = ref[:, [1, 2, 0]] + np.array([1.5, 2, 3])
    assert aligned_ca(rotated, ref) == pytest.approx(ref)
    assert not np.allclose(aligned_ca(-ref, ref), ref)
