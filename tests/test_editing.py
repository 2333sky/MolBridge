import csv
import gzip
import io
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from molbridge.api import app
from molbridge.client import Client, Editor
from molbridge.geometry import atoms, measure
from molbridge.models import schema

DATA = Path("tests/data")
UBQ = (DATA / "1UBQ.pdb").read_text()
DNA = (DATA / "1BNA.pdb").read_text()
CHI = ["A:6:N", "A:6:CA", "A:6:CB", "A:6:CG"]
ROTATE = dict(kind="torsion", atoms=CHI, degrees=60)
BIASES = [
    dict(atoms=["A:5:CA", "A:6:CA"], target=4, k=100),
    dict(atoms=CHI[:3], target=113, k=100),
    dict(atoms=CHI, target=60, k=100),
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MOLBRIDGE_TOKEN", "a" * 40)
    monkeypatch.setenv("MOLBRIDGE_DB", str(tmp_path / "test.db"))
    with TestClient(
        app,
        base_url="http://testserver/v1/",
        headers={"Authorization": "Bearer " + "a" * 40},
    ) as http:
        c = Client()
        c.http.close()
        c.http = http
        yield c


def result(c, operation, pdb, **kw):
    job = c.submit(dict(operation=operation, pdb=pdb, **kw))
    done = c.wait(job["id"], timeout=120)
    return c.status(done["id"], include_result=True)["result"]


def test_geometry(client):
    assert client.http.post("http://testserver/mcp", json={}).status_code == 404
    r = client.geometry(
        UBQ, measurements=[CHI, CHI[:3], CHI[:2]], center="A:6:CA", limit=3
    )
    assert [m["unit"] for m in r["measurements"]] == ["degree", "degree", "angstrom"]
    assert r["measurements"][0]["value"] == pytest.approx(-175.56, abs=0.01)
    assert len(r["neighbors"]) == 3 and r["total_neighbors"] > 3
    assert (
        client.http.post("geometry", json={"pdb": UBQ, "center": "B:9:XX"}).status_code
        == 422
    )
    with pytest.raises(ValueError):
        measure([(0, 0, 0), (0, 1, 0), (0, 2, 0), (0, 1, 0)])
    for options in [
        dict(biases=[dict(atoms=CHI[:2], k=10, target=-2)]),
        dict(protonation={"A:68": "HIP"}),
        dict(anchors=[dict(atom="A:1:CA", xyz_angstrom=[1, 2], k_kj_mol_nm2=5)]),
    ]:
        with pytest.raises(ValueError):
            schema.validate_python(dict(operation="openmm.energy", pdb=UBQ, **options))


@pytest.mark.native
def test_torsion_and_history(client):
    editor = Editor(client, UBQ)
    done = editor.apply(moves=[ROTATE])
    assert done["summary"]["changes"]["counts"] == {"moved": 4}
    assert editor.measure(measurements=[CHI])["measurements"][0][
        "value"
    ] == pytest.approx(60, abs=0.1)
    assert client.table(done["id"], "changes")["rows"][0]["atom"].startswith("A:6:")
    first = editor.current
    editor.undo()
    assert editor.measure(measurements=[CHI])["measurements"][0][
        "value"
    ] == pytest.approx(-175.56, abs=0.01)
    assert editor.redo() == first
    with pytest.raises(RuntimeError, match="ring"):
        editor.apply(
            moves=[
                dict(
                    kind="torsion",
                    atoms=["A:4:CB", "A:4:CG", "A:4:CD1", "A:4:CE1"],
                    degrees=5,
                )
            ]
        )
    gap = "\n".join(line for line in UBQ.splitlines() if int(line[22:26]) != 7)
    with pytest.raises(RuntimeError, match="chain gaps"):
        result(client, "openmm.edit", gap, moves=[ROTATE])
    assert editor.current == first
    editor.undo()
    branch = editor.apply(
        moves=[dict(kind="position", atom="A:6:CA", xyz_angstrom=[25, 39, 14])]
    )
    assert branch["parent_id"] == done["id"]
    assert branch["options"]["source_artifact"] == "original.pdb"
    assert editor.measure(center="A:6:CA")["center_angstrom"] == [25, 39, 14]
    with pytest.raises(IndexError):
        editor.redo()


@pytest.mark.native
def test_repair_and_heterogens(client):
    incomplete = "\n".join(
        line
        for line in UBQ.splitlines()
        if line[12:16].strip() != "NZ" or int(line[22:26]) != 6
    )
    fixed = result(client, "openmm.edit", incomplete, repair_missing_heavy=True)
    assert "A:6:NZ" in atoms(fixed["pdb"])
    assert fixed["changes"]["counts"]["added"] == 1
    with gzip.open(DATA / "4HHB.pdb.gz", "rt") as stream:
        hb = stream.read()
    alpha = result(client, "openmm.edit", hb, keep_chains=["A"], delete_water=True)
    after = atoms(alpha["pdb"])
    assert len(after) == 1112 and all(key.startswith("A:") for key in after)
    assert after["A:142:FE"] == atoms(hb)["A:142:FE"]
    assert not any(name == "HOH" for name, _ in after.values())


@pytest.mark.native
def test_dna_complex(client):
    moved = result(
        client,
        "openmm.edit",
        DNA,
        moves=[dict(kind="translate", chain="B", delta_angstrom=[1, 2, 3])],
    )
    original, edited = atoms(DNA), atoms(moved["pdb"])
    assert len(original) == len(edited) == 486
    for key, (_, xyz) in edited.items():
        assert tuple(
            x - y for x, y in zip(xyz, original[key][1], strict=True)
        ) == pytest.approx((1, 2, 3) if key.startswith("B:") else (0, 0, 0))
    energy = result(
        client,
        "openmm.energy",
        DNA,
        forcefield="amber14-all",
        add_hydrogens=True,
        components=True,
    )
    assert energy["atoms"] == 758
    assert sum(energy["components_kj_mol"].values()) == pytest.approx(
        energy["potential_kj_mol"], abs=0.05
    )


@pytest.mark.native
def test_local_minimum_and_restraint_energy(client):
    prepared = result(
        client, "openmm.energy", UBQ, add_hydrogens=True, protonation={"A:68": "HIP"}
    )
    assert prepared["variants"]["A:68"] == "HIP"
    pdb = prepared["pdb"]
    test = result(client, "openmm.energy", pdb, biases=BIASES, components=True)
    for label, bias, value in zip(
        ("DistanceTargets", "AngleTargets", "TorsionTargets"),
        BIASES,
        test["initial_geometry"],
        strict=True,
    ):
        delta = value - bias["target"]
        dx = (
            delta / 10
            if len(bias["atoms"]) == 2
            else math.radians((delta + 180) % 360 - 180)
        )
        actual = next(
            v for k, v in test["components_kj_mol"].items() if k.endswith(label)
        )
        assert actual == pytest.approx(0.5 * bias["k"] * dx**2, abs=0.001)
    refined = result(
        client,
        "openmm.minimize",
        pdb,
        movable_residues=["A:6"],
        biases=BIASES,
        anchors=[dict(atom="A:6:CG", xyz_angstrom=[26, 39, 14], k_kj_mol_nm2=500)],
        max_iterations=40,
    )
    assert refined["potential_kj_mol"] < refined["initial_kj_mol"]
    assert refined["movable_atoms"] == 22
    residual = refined["residual_forces"]
    assert residual["mobile_particles"] == 22
    assert residual["max_atom"].startswith("A:6:")
    rms = residual["rms_component_kj_mol_nm"]
    assert 0 < rms <= residual["max_norm_kj_mol_nm"]
    assert residual["rms_within_tolerance"] == (rms <= 10)
    before = atoms(pdb)
    for key, atom in atoms(refined["pdb"]).items():
        if not key.startswith("A:6:"):
            assert before[key] == atom
    segment = client.wait(
        client.submit(dict(operation="openmm.md", pdb=pdb, steps=3, biases=BIASES))[
            "id"
        ]
    )
    child = client.wait(
        client.submit(
            dict(operation="openmm.resume", parent_job_id=segment["id"], steps=3)
        )["id"]
    )
    assert child["summary"]["initial_geometry"] == pytest.approx(
        segment["summary"]["final_geometry"]
    )
    rows = client.table(child["id"], "biases")["rows"]
    assert [int(row["step"]) for row in rows] == [4, 5, 6]
    assert float(rows[-1]["3_degree"]) == pytest.approx(
        child["summary"]["final_geometry"][2]
    )


@pytest.mark.native
def test_packing_gradients_and_cross_engine(client):
    score = client.wait(
        client.submit(dict(operation="tmol.score", pdb=UBQ, gradients=True))["id"]
    )
    grad = client.http.get(
        f"jobs/{score['id']}/artifacts/gradients.csv"
    ).raise_for_status()
    rows = list(csv.DictReader(io.StringIO(grad.text)))
    base = atoms(client.status(score["id"], include_result=True)["result"]["pdb"])
    assert len(rows) == 1231 and {row["atom"] for row in rows} == set(base)
    assert max(
        math.hypot(*(float(v) for k, v in row.items() if k != "atom")) for row in rows
    ) == pytest.approx(score["summary"]["max_gradient_score_per_angstrom"])
    job = client.wait(
        client.submit(
            dict(
                operation="tmol.edit",
                pdb=UBQ,
                replacements=[dict(residue="A:6", expected="LYS", identity="SER")],
                shell_angstrom=3,
                chi_iterations=8,
            )
        )["id"]
    )
    changed = atoms(client.status(job["id"], include_result=True)["result"]["pdb"])
    assert changed["A:6:OG"][0] == "SER" and "A:6:NZ" not in changed
    assert len(job["summary"]["packed_residues"]) > 1
    for key, atom in changed.items():
        if key.rsplit(":", 1)[0] not in job["summary"]["packed_residues"]:
            assert atom == base[key]
    chi = result(
        client,
        "tmol.minimize",
        UBQ,
        space="chi",
        movable_residues=["A:6"],
        max_iterations=8,
    )
    for key, atom in atoms(chi["pdb"]).items():
        if not key.startswith("A:6:") or key in CHI[:3]:
            assert atom == base[key]
    assert chi["score"] < chi["initial_score"]
    energy = result(client, "openmm.energy", {"job_id": job["id"]})
    assert math.isfinite(energy["potential_kj_mol"]) and energy["atoms"] == len(changed)
    with pytest.raises(RuntimeError, match="disulfide"):
        result(
            client,
            "tmol.edit",
            (DATA / "1CRN.pdb").read_text(),
            replacements=[dict(residue="A:4", expected="CYS", identity="SER")],
        )


def test_reject_paths_and_incompatible_parameters(client):
    for task in [
        dict(operation="tmol.score", interaction=dict(left=["A:6"], right=["A:6"])),
        dict(operation="openmm.md", steps=1, measurements=[["A:1:N", "A:1:N"]]),
    ]:
        assert client.http.post("jobs", json=task | dict(pdb=UBQ)).status_code == 422
    for extra in [
        dict(forcefield={"amber_sha256": "../input"}),
        dict(forcefield={"amber_sha256": "0" * 64}, add_hydrogens=True),
        dict(forcefield={"amber_sha256": "0" * 64}, solvent="tip3p"),
        dict(pdb={"job_id": "a" * 32, "artifact": "system.xml"}),
    ]:
        assert (
            client.http.post(
                "jobs", json=dict(operation="openmm.energy", pdb=UBQ) | extra
            ).status_code
            == 422
        )


@pytest.mark.native
def test_amber_integrity_and_missing_gpu(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MOLBRIDGE_AMBER_DIR", str(tmp_path))
    # Workers inherit startup configuration on their first task.
    (tmp_path / ("a" * 64 + ".prmtop")).write_text("wrong digest")
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        result(client, "openmm.energy", UBQ, forcefield={"amber_sha256": "a" * 64})
    monkeypatch.setenv("OPENMM_PLATFORM", "invalid_device")
    with pytest.raises(RuntimeError, match="invalid_device"):
        result(client, "openmm.energy", UBQ)


@pytest.mark.native
def test_editor_cif_history(client):
    editor = Editor(client, UBQ)
    first = editor.apply("tmol.edit", repack=["A:6"], output_format="cif")
    assert editor.current == {"job_id": first["id"], "artifact": "final.cif"}
    assert editor.format == "cif"
    score = editor.apply("tmol.score")
    assert score["parent_id"] == first["id"]
    assert editor.current["job_id"] == first["id"]
    assert editor.undo()["artifact"] == "original.pdb"
    assert editor.format == "pdb"
    assert editor.redo()["artifact"] == "final.cif"
    with pytest.raises(ValueError):
        editor.apply("openmm.energy")
