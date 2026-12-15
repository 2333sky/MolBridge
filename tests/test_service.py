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


CRN = Path("tests/data/1CRN.pdb").read_text()
UBQ = Path("tests/data/1UBQ.pdb").read_text()


def test_inspection_and_protocol_limits(client):
    inspected = client.post("/v1/inspect", json={"pdb": CRN}).json()
    assert inspected["chains"] == {"A": 46} and not inspected["suspect_peptide_bonds"]
    without_3 = "\n".join(line for line in CRN.splitlines() if int(line[22:26]) != 3)
    assert (
        client.post("/v1/inspect", json={"pdb": without_3}).json()[
            "suspect_peptide_bonds"
        ][0]["from"]
        == "A:2"
    )
    assert client.post("/v1/inspect", json={"pdb": CRN + CRN}).status_code == 422
    for extra in [
        dict(water={}),
        dict(pressure_bar=1),
        dict(report_interval=3),
        dict(steps=5001, report_interval=1),
        dict(solvent="tip3p"),
        dict(
            solvent="tip3p",
            water={"padding_nm": 0.8, "cutoff_nm": 1},
            minimize_iterations=1,
        ),
    ]:
        assert (
            client.post(
                "/v1/jobs", json=TASK | {"operation": "openmm.md", "steps": 10} | extra
            ).status_code
            == 422
        )
    assert (
        client.post(
            "/v1/jobs",
            json={
                "operation": "openmm.resume",
                "parent_job_id": "../unsafe",
                "steps": 1,
            },
        ).status_code
        == 422
    )


@pytest.mark.native
def test_openmm_provenance_and_retry(client):
    import hashlib

    task = TASK | dict(pdb=CRN, components=True, solvent="gbn2")
    headers = {"Idempotency-Key": "key.1"}
    job = client.post("/v1/jobs", json=task, headers=headers).json()
    assert client.post("/v1/jobs", json=task, headers=headers).json()["id"] == job["id"]
    assert client.post("/v1/jobs", json=TASK, headers=headers).status_code == 409
    url = "/v1/jobs/" + job["id"]
    done = wait(client, url)
    r = done["result"]
    assert r["atoms"] == 642 and len(r["disulfides"]) == 3
    assert sum(r["components_kj_mol"].values()) == pytest.approx(
        r["potential_kj_mol"], abs=0.02
    )
    assert "pdb" not in done["summary"]
    pdb = client.get(url + "/artifacts/final.pdb")
    assert (
        hashlib.sha256(pdb.content).hexdigest()
        == done["artifacts"]["final.pdb"]["sha256"]
    )
    assert client.get(url + "/artifacts/missing").status_code == 404
    ref = dict(job_id=job["id"])
    assert client.post("/v1/inspect", json={"pdb": ref}).json()["atoms"] == 642
    child = wait(
        client,
        submit(
            client,
            dict(
                operation="openmm.minimize",
                pdb=ref,
                max_iterations=15,
                ca_restraint=dict(residues=["A:1", "A:10"], k_kj_mol_nm2=500),
            ),
        ),
    )
    assert child["result"]["restrained_ca"] == 2 and child["parent_id"] == job["id"]
    assert child["input_sha256"] == done["artifacts"]["final.pdb"]["sha256"]
    assert client.get("/v1/jobs?limit=1").json()["jobs"][0]["id"] == child["id"]
    client.headers.clear()
    assert client.get(url + "/artifacts/final.pdb").status_code == 401


@pytest.mark.native
def test_tmol_real_proteins(client):
    task = {"operation": "tmol.score", "pdb": CRN, "per_residue": True, "top_pairs": 5}

    def run(**extra):
        job = wait(client, submit(client, extra))
        assert job["status"] == "succeeded", job["error"]
        return job["result"]

    scored = run(**task)
    assert len(scored["pairs"]) == 5 and len(scored["residues"]) == 46
    assert sum(x["score"] for x in scored["residues"]) == pytest.approx(
        scored["score"], abs=0.001
    )
    assert sum(scored["weighted_terms"].values()) == pytest.approx(
        scored["score"], abs=0.001
    )
    assert scored["score"] == pytest.approx(31.165, abs=0.1)
    pair = scored["pairs"][0]
    for left, right in [(pair["i"], pair["j"]), (pair["j"], pair["i"])]:
        detail = run(
            operation="tmol.score",
            pdb=CRN,
            interaction=dict(left=[left], right=[right]),
            per_residue=left == pair["i"],
        )["interaction"]
        assert detail["residue_pairs"] == 1
        assert detail["score"] == pytest.approx(pair["score"], abs=0.001)
        assert sum(detail["weighted_terms"].values()) == pytest.approx(detail["score"])
    pid = app.state.queue.workers[0].process.pid
    minimized = run(
        operation="tmol.minimize",
        pdb=CRN,
        movable_residues=["A:4", "A:5"],
        max_iterations=10,
    )
    assert sum(minimized["initial_weighted_terms"].values()) == pytest.approx(
        minimized["initial_score"], abs=0.001
    )
    assert minimized["score"] < minimized["initial_score"]

    def frozen(pdb):
        return [
            line[:54]
            for line in pdb.splitlines()
            if line.startswith("ATOM") and int(line[22:26]) not in (4, 5)
        ]

    assert frozen(minimized["pdb"]) == frozen(scored["pdb"])
    relaxed = run(operation="tmol.relax", pdb=CRN, iterations_per_stage=4)
    assert relaxed["score"] < relaxed["initial_score"]
    batch = run(operation="tmol.batch_score", pdb=[UBQ, PDB, CRN])
    assert batch["scores"] == pytest.approx([194.819, 7.46, scored["score"]], abs=0.1)
    assert app.state.queue.workers[0].process.pid == pid


@pytest.mark.native
def test_explicit_trajectory_and_restart(client, tmp_path):
    import csv
    import io

    import numpy as np
    from biotraj.dcd import DCDTrajectoryFile
    from openmm import app as mmapp
    from openmm import unit

    task = dict(
        operation="openmm.md",
        pdb=CRN,
        solvent="tip3p",
        water=dict(salt_molar=0.15),
        pressure_bar=1.0,
        add_hydrogens=True,
        minimize_iterations=50,
        steps=50,
        report_interval=10,
        measurements=[
            ["A:1:CA", "A:2:CA"],
            ["A:1:N", "A:1:CA", "A:1:C", "A:2:N"],
        ],
    )
    url = submit(client, task)
    stages = set()
    while True:
        job = client.get(url, params={"wait_s": 10}).json()
        if job["status"] not in ("running", "queued"):
            break
        if job["progress"]:
            stages.add(job["progress"]["stage"])
    assert job["status"] == "succeeded", job
    assert "minimize" in stages
    s = job["summary"]
    assert s["frames"] == 5 and s["atoms"] > 7000 and s["solvent_counts"]["NA"] > 0
    assert s["minimized_kj_mol"] < s["initial_kj_mol"]
    assert "STEP 50" in client.get(url + "/preview.pdb").text
    base = url + "/artifacts/"
    trajectory = client.get(base + "trajectory.dcd")
    piece = client.get(base + "trajectory.dcd", headers={"Range": "bytes=4-7"})
    assert piece.status_code == 206 and piece.content == b"CORD"
    file = tmp_path / "traj.dcd"
    file.write_bytes(trajectory.content)
    with DCDTrajectoryFile(str(file), "r") as reader:
        coords, lengths, angles = reader.read()
    assert coords.shape == (5, s["atoms"], 3)
    assert lengths[-1] == pytest.approx(np.diag(s["box_vectors_nm"]) * 10, abs=0.001)
    final = mmapp.PDBFile(io.StringIO(client.get(base + "final.pdb").text))
    assert coords[-1] == pytest.approx(
        np.asarray(final.positions.value_in_unit(unit.angstrom)), abs=0.0006
    )
    obs = list(csv.DictReader(io.StringIO(client.get(base + "observables.csv").text)))
    assert [int(r["step"]) for r in obs] == [10, 20, 30, 40, 50]
    assert float(obs[-1]["potential_kj_mol"]) == pytest.approx(
        s["potential_kj_mol"], abs=0.1
    )
    assert len(client.get(base + "rmsf.csv").text.splitlines()) == 47
    assert s["thermal_dof"] > 0
    assert s["sampling_ns_day"] == pytest.approx(0.05 * 86.4 / s["sampling_s"])
    assert "biases.csv" not in job["artifacts"]
    reads = client.get(url + "/tables/measurements").json()["rows"]
    cas = [a.index for a in final.topology.atoms() if a.name == "CA"]
    assert len(reads) == 5
    for row, frame, box in zip(reads, coords, lengths, strict=True):
        delta = frame[cas[0]] - frame[cas[1]]
        expected = np.linalg.norm(delta - box * np.rint(delta / box))
        assert float(row["1_angstrom"]) == pytest.approx(expected, abs=1e-4)
    extract = dict(operation="openmm.frame", parent_job_id=job["id"], frame_index=2)
    frame = wait(client, submit(client, extract))
    assert frame["status"] == "succeeded", frame["error"]
    assert frame["input_sha256"] == job["artifacts"]["trajectory.dcd"]["sha256"]
    assert frame["summary"]["step"] == 30
    assert frame["summary"]["time_ps"] == pytest.approx(0.03)
    solute = mmapp.PDBFile(io.StringIO(frame["result"]["pdb"]))
    assert solute.topology.getNumAtoms() == s["solute_atoms"]
    assert np.asarray(solute.positions.value_in_unit(unit.angstrom)) == pytest.approx(
        coords[2, : s["solute_atoms"]], abs=0.0006
    )
    assert client.post("/v1/jobs", json=extract | {"frame_index": 5}).status_code == 409
    measured = client.post(
        "/v1/geometry",
        json={"pdb": {"job_id": frame["id"]}, "measurements": task["measurements"]},
    )
    assert measured.json()["measurements"][0]["value"] == pytest.approx(
        float(reads[2]["1_angstrom"]), abs=0.002
    )
    resume = dict(
        operation="openmm.resume", parent_job_id=job["id"], steps=20, report_interval=10
    )
    child = wait(client, submit(client, resume))
    assert child["status"] == "succeeded", child["error"]
    assert child["summary"]["initial_kj_mol"] == pytest.approx(
        s["potential_kj_mol"], abs=0.1
    )
    assert child["summary"]["start_step"] == 50 and child["summary"]["end_step"] == 70
    assert child["summary"]["time_ps"] == pytest.approx(0.07)
    assert child["summary"]["initial_measurements"] == pytest.approx(
        s["final_measurements"]
    )
    path = "/v1/jobs/" + child["id"] + "/tables/measurements"
    assert [int(r["step"]) for r in client.get(path).json()["rows"]] == [60, 70]
    (app.state.queue.root / job["id"] / "trajectory.dcd").write_bytes(b"corrupt")
    assert "integrity" in wait(client, submit(client, extract))["error"]
    (app.state.queue.root / job["id"] / "restart.chk").write_bytes(b"corrupt")
    assert "integrity" in wait(client, submit(client, resume))["error"]


@pytest.mark.native
def test_parallel_cancel_and_recycle(tmp_path, monkeypatch):
    monkeypatch.setenv("MOLBRIDGE_TOKEN", "b" * 40)
    monkeypatch.setenv("MOLBRIDGE_DB", str(tmp_path / "jobs.db"))
    monkeypatch.setenv("MOLBRIDGE_WORKERS", "2")
    monkeypatch.setenv("MOLBRIDGE_RECYCLE", "1")
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer " + "b" * 40
        slow = submit(client, TASK | dict(operation="openmm.md", steps=5000000))
        fast = submit(client, TASK)
        assert wait(client, fast)["status"] == "succeeded"
        assert client.get(slow).json()["status"] == "running"
        assert client.delete(slow).json()["status"] == "cancelled"
        assert wait(client, submit(client, TASK))["status"] == "succeeded"
        assert client.get(slow).json()["artifacts"] == {}


@pytest.mark.native
def test_artifact_quota_and_automatic_stride(client):
    task = TASK | dict(operation="openmm.md", steps=101)
    job = wait(client, submit(client, task))
    assert job["summary"]["frames"] == 51
    assert job["summary"]["first_report_step"] == 1
    assert (
        client.get("/v1/jobs/" + job["id"] + "/artifacts/observables.csv")
        .text.splitlines()[-1]
        .startswith("101,")
    )
    size = sum(info["bytes"] for info in job["artifacts"].values())
    assert client.get("/v1/capabilities").json()["artifact_bytes"] == size
    app.state.queue.budget = size + 1
    failed = wait(client, submit(client, TASK))
    assert failed["status"] == "failed" and "quota" in failed["error"]
    assert not failed["artifacts"]
    assert not (app.state.queue.root / failed["id"]).exists()


@pytest.mark.native
def test_minimization_trace(client):
    import csv
    import math

    task = TASK | dict(operation="openmm.minimize", max_iterations=6)
    url = submit(client, task | dict(trace_minimization=True))
    job = wait(client, url)
    assert job["status"] == "succeeded", job
    rows = list(
        csv.DictReader(
            client.get(url + "/artifacts/minimization.csv").text.splitlines()
        )
    )
    assert len(rows) == job["result"]["minimization_reports"] > 0
    page = client.get(url + "/tables/minimization?limit=1").json()
    assert page["rows"] == rows[:1]
    assert page["next_offset"] == 1
    assert [int(row["report"]) for row in rows] == list(range(1, len(rows) + 1))
    assert all(math.isfinite(float(x)) for row in rows for x in row.values())
    assert float(rows[-1]["system_kj_mol"]) == pytest.approx(
        job["result"]["potential_kj_mol"], abs=0.01
    )
    assert all(float(row["penalty_kj_mol"]) == 0 for row in rows)
    plain = wait(client, submit(client, task))
    assert "minimization.csv" not in plain["artifacts"]
    assert "minimization_reports" not in plain["result"]


def cif_sample(name):
    import gemmi

    structure = gemmi.read_structure(f"tests/data/{name}.pdb")
    structure.setup_entities()
    structure.assign_label_seq_id(True)
    return structure.make_mmcif_document().as_string()


def test_cif_validation(client):
    data = {"format": "cif", "pdb": cif_sample("1UBQ")}
    audit = client.post("/v1/inspect", json=data).json()
    assert audit["mapping"]["residues"][5]["id"] == "A:6"
    assert audit["residues"] == 76
    assert client.post("/v1/jobs", json=TASK | data).status_code == 422
    for text in ["data_empty", data["pdb"] + "\ndata_second\n", "data_bad\nloop_\n"]:
        assert client.post("/v1/inspect", json=data | {"pdb": text}).status_code == 422


@pytest.mark.native
def test_cif_revisions(client):
    source = cif_sample("1UBQ")

    def run(pdb, operation, **options):
        path = submit(
            client, dict(operation=operation, pdb=pdb, format="cif", **options)
        )
        job = wait(client, path)
        assert job["status"] == "succeeded", job["error"]
        assert {"original.cif", "final.cif", "mapping.json"} <= job["artifacts"].keys()
        assert "final.pdb" not in job["artifacts"]
        return job

    scored = run(source, "tmol.score", per_residue=True)
    assert len(scored["result"]["residues"]) == 76
    edited = run(
        source,
        "tmol.edit",
        replacements=[dict(residue="A:6", expected="LYS", identity="SER")],
    )
    assert "changes.csv" in edited["artifacts"]
    child = run(
        {"job_id": edited["id"], "artifact": "final.cif"}, "tmol.edit", repack=["A:6"]
    )
    assert child["parent_id"] == edited["id"]


@pytest.mark.native
def test_cif_disulfide_global_repack(client):
    data = dict(pdb=cif_sample("1CRN"), format="cif")
    score = wait(client, submit(client, dict(**data, operation="tmol.score")))
    assert score["status"] == "succeeded", score["error"]
    assert score["result"]["score"] == pytest.approx(31.165, abs=0.1)
    task = dict(**data, operation="tmol.edit", repack_all=True)
    assert client.post("/v1/jobs", json=task | {"repack": ["A:1"]}).status_code == 422
    job = wait(client, submit(client, task))
    assert job["status"] == "succeeded", job["error"]
    assert len(job["result"]["packed_residues"]) == 40


def test_cif_author_keys(client):
    text = """data_keys
loop_
_atom_site.label_asym_id
_atom_site.auth_asym_id
_atom_site.label_seq_id
_atom_site.auth_seq_id
_atom_site.pdbx_PDB_ins_code
_atom_site.label_comp_id
_atom_site.label_atom_id
_atom_site.label_alt_id
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
A LONG 1 -9 B GLY CA . 1 2 3
"""

    def inspect(text):
        return client.post("/v1/inspect", json={"format": "cif", "pdb": text})

    key = inspect(text).json()["mapping"]["residues"][0]
    assert key["id"] == "LONG:-9B" and key["label_asym_id"] == "A"
    for extra in [
        "A LONG 1 -9 B GLY CA . 4 5 6",
        "B LONG 2 -9 B GLY CB . 4 5 6",
        "A LONG 1 -9 B GLY C A 4 5 6",
        "A LONG 1 -9 B GLY C . nan 5 6",
    ]:
        assert inspect(text + extra + "\n").status_code == 422
