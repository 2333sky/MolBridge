"""Optional integration check against the openmmtools LysozymeImplicit dataset."""

import hashlib
import io
import sys
from pathlib import Path

from openmm import Platform, VerletIntegrator, app, unit

from molbridge.client import Client

root = Path(sys.argv[1])
digest = "b63a05ad70c60fb94895532f28c7fd9579463230a1af3859b0c65e9e8085e758"
topology = root / (digest + ".prmtop")
crd = root / "lysozyme.crd"
assert hashlib.sha256(topology.read_bytes()).hexdigest() == digest
assert (
    hashlib.sha256(crd.read_bytes()).hexdigest()
    == "91dc19bad16bc1554436694a91ea5b183ea9a8ae0de012499d64d889a5f49819"
)
amber = app.AmberPrmtopFile(str(topology))
output = io.StringIO()
app.PDBFile.writeFile(amber.topology, app.AmberInpcrdFile(str(crd)).positions, output)
text = output.getvalue()
system = amber.createSystem(implicitSolvent=app.OBC2)
sim = app.Simulation(
    amber.topology, system, VerletIntegrator(0.001), Platform.getPlatformByName("CPU")
)
sim.context.setPositions(app.PDBFile(io.StringIO(text)).positions)
expected = (
    sim.context.getState(energy=True)
    .getPotentialEnergy()
    .value_in_unit(unit.kilojoules_per_mole)
)
with Client() as client:
    task = dict(
        operation="openmm.energy",
        pdb=text,
        forcefield={"amber_sha256": digest},
        solvent="obc2",
    )
    actual = client.wait(client.submit(task)["id"])["summary"]
    print(actual["atoms"], expected, actual["potential_kj_mol"])
    assert actual["atoms"] == 2621 and abs(actual["potential_kj_mol"] - expected) < 0.1
    local = client.wait(
        client.submit(
            task
            | dict(
                operation="openmm.minimize",
                movable_residues=["A:163"],
                max_iterations=10,
            )
        )["id"]
    )["summary"]
    print(local["movable_atoms"], local["initial_kj_mol"], local["potential_kj_mol"])
    assert (
        local["movable_atoms"] == 18
        and local["potential_kj_mol"] < local["initial_kj_mol"]
    )
    assert local["residual_forces"]["mobile_particles"] == 18
    ligand = list(amber.topology.residues())[-1]
    atom = next(a for a in ligand.atoms() if a.element.symbol == "C")
    contact = ["A:1:CA", "A:163:" + atom.name]
    segment = client.wait(
        client.submit(
            task
            | dict(
                operation="openmm.md",
                measurements=[contact],
                minimize_iterations=10,
                steps=4,
                report_interval=2,
            )
        )["id"]
    )
    frame = client.wait(
        client.submit(
            dict(operation="openmm.frame", parent_job_id=segment["id"], frame_index=0)
        )["id"]
    )
    reference = {"job_id": frame["id"]}
    reading = client.geometry(reference, measurements=[contact])["measurements"][0]
    first = client.table(segment["id"], "measurements")["rows"][0]
    assert abs(reading["value"] - float(first["1_angstrom"])) < 0.002
    replay = client.wait(client.submit(task | {"pdb": reference})["id"])
    assert replay["summary"]["atoms"] == actual["atoms"]
    print("Ligand frame", frame["summary"]["step"], reading["value"])
    try:
        client.wait(
            client.submit(
                task
                | dict(
                    pdb="\n".join(
                        line
                        for line in text.splitlines()
                        if not line.startswith("CONECT")
                    )
                )
            )["id"]
        )
    except RuntimeError as exc:
        assert "topology mismatch" in str(exc)
    else:
        raise AssertionError("Missing ligand connectivity was accepted")
