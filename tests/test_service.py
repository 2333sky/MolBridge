import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from molbridge.api import app
from molbridge.queue import Queue

PDB = Path("examples/gly.pdb").read_text()
TASK = dict(operation="openmm.energy", pdb=PDB, add_hydrogens=True)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MOLBRIDGE_TOKEN", "a" * 40)
    monkeypatch.setenv("MOLBRIDGE_DB", str(tmp_path / "test.db"))
    with TestClient(app) as c:
        c.headers["Authorization"] = "Bearer " + "a" * 40
        yield c


def test_validation(client):
    assert client.get("/health").is_success
    assert client.get("/v1/jobs/no").status_code == 404
    for extra in [
        dict(pdb="file:///tmp/input"),
        dict(operation="shell"),
        dict(forcefield="../../x"),
        dict(operation="openmm.md", steps=-1),
        dict(pdb=PDB.replace("0.000", "  nan")),
        dict(foo=3),
    ]:
        r = client.post("/v1/jobs", json=TASK | extra)
        assert r.status_code == 422 and "GLY A" not in r.text
    assert client.post("/v1/jobs", content=b"x" * 2000001).status_code == 413
    client.headers.clear()
    assert client.post("/v1/jobs", json=TASK).status_code == 401


def submit(client, task):
    r = client.post("/v1/jobs", json=task)
    assert r.status_code == 202, r.text
    return "/v1/jobs/" + r.json()["id"]


def wait(client, url):
    for _ in range(1200):
        data = client.get(url, params={"include_result": True}).json()
        if data["status"] not in ("queued", "running"):
            return data
        time.sleep(0.1)
    pytest.fail("Job took too long")


@pytest.mark.native
@pytest.mark.parametrize(
    "op,options",
    [
        ("openmm.energy", dict(forces=True)),
        ("openmm.minimize", dict(solvent="obc2", forcefield="ff19SB")),
        ("openmm.md", dict(steps=5)),
        ("tmol.score", {}),
        ("tmol.minimize", dict(max_iterations=3)),
    ],
)
def test_engines(client, op, options):
    assert op in client.get("/v1/capabilities").json()["operations"]
    if op.startswith("openmm"):
        options["add_hydrogens"] = True
    url = submit(client, dict(operation=op, pdb=PDB, **options))
    job = wait(client, url)
    assert job["status"] == "succeeded", job
    assert job["engine_version"] and len(job["input_sha256"]) == 64
    assert "result" not in client.get(url).json()
    result = job["result"]
    assert "ATOM" in result["pdb"]
    if op == "openmm.energy":
        assert len(result["forces_kj_mol_nm"]) == result["atoms"] == 24
    if op == "openmm.minimize":
        assert result["potential_kj_mol"] < result["initial_kj_mol"]
    if op == "openmm.md":
        assert result["time_ps"] == pytest.approx(0.005)
    if op.startswith("tmol"):
        assert result.get("initial_score", result["score"]) == pytest.approx(
            7.46, abs=0.05
        )
        if op.endswith("minimize"):
            assert result["score"] < result["initial_score"]


@pytest.mark.native
def test_failure_and_recovery(client):
    assert (
        wait(client, submit(client, TASK | {"add_hydrogens": False}))["status"]
        == "failed"
    )
    assert wait(client, submit(client, TASK))["status"] == "succeeded"


def test_restart(tmp_path):
    path = str(tmp_path / "test.db")
    q = Queue(path, 2, 5, 60)
    from molbridge.models import schema

    first, second = [q.submit(schema.validate_python(TASK))["id"] for _ in range(2)]
    q.db.execute("UPDATE jobs SET status='running' WHERE id=?", (first,))
    q.close()
    q = Queue(path, 2, 5, 60)
    assert q.get(first)["status"] == "failed"
    assert q.get(second)["status"] == "queued"
    q.close()


@pytest.mark.native
def test_batch(client):
    url = submit(
        client,
        {"operation": "tmol.batch_score", "pdb": [PDB, PDB.replace("1.460", "1.510")]},
    )
    job = wait(client, url)
    assert job["status"] == "succeeded", job
    result = job["result"]
    assert result["scores"][0] == pytest.approx(7.46, abs=0.05)
    assert result["scores"][0] != result["scores"][1]
    for i in range(2):
        assert sum(t[i] for t in result["weighted_terms"].values()) == pytest.approx(
            result["scores"][i], abs=0.0001
        )


@pytest.mark.native
def test_cancel_limit_timeout(client):
    q = app.state.queue
    q.limit = 2
    q.timeout = 1
    task = {"operation": "tmol.score", "pdb": PDB}
    first = submit(client, task)
    second = submit(client, task)
    assert client.post("/v1/jobs", json=task).status_code == 429
    assert client.delete(second).json()["status"] == "cancelled"
    assert client.delete(first).json()["status"] == "cancelled"
    assert wait(client, submit(client, task))["error"] == "Execution timeout"
    assert client.get(first).json()["status"] == "cancelled"
