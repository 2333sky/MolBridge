"""From the repository root, run with a configured MolBridge service."""

import json
from pathlib import Path
from time import monotonic

from molbridge.client import Client


def run(client, task):
    start = monotonic()
    job = client.submit(task)
    print(task["operation"], job["id"], flush=True)
    job = client.wait(job["id"])
    folder = Path("runs") / job["id"]
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps(job, indent=2))
    for name in job["artifacts"]:
        client.download(job["id"], name, folder / name)
    print(round(monotonic() - start, 2), "s including transfers", flush=True)
    return job


def main():
    crn, ubq = [
        Path(f"tests/data/{entry}.pdb").read_text() for entry in ("1CRN", "1UBQ")
    ]
    with Client() as client:
        for text in (crn, ubq):
            audit = client.inspect(text)
            print(audit)
            if audit["suspect_peptide_bonds"] or audit["missing_backbone"]:
                raise ValueError("Please check input structures")
        run(
            client,
            dict(operation="tmol.score", pdb=crn, per_residue=True, top_pairs=20),
        )
        run(client, dict(operation="tmol.batch_score", pdb=[crn, ubq]))
        run(client, dict(operation="tmol.relax", pdb=crn, iterations_per_stage=10))
        minimized = run(
            client,
            dict(
                operation="openmm.minimize", pdb=ubq, add_hydrogens=True, solvent="gbn2"
            ),
        )
        run(
            client,
            dict(
                operation="openmm.energy",
                pdb=dict(job_id=minimized["id"]),
                solvent="gbn2",
                components=True,
            ),
        )
        segment = run(
            client,
            dict(
                operation="openmm.md",
                pdb=crn,
                add_hydrogens=True,
                solvent="tip3p",
                water=dict(salt_molar=0.15),
                pressure_bar=1.0,
                minimize_iterations=100,
                steps=1000,
                report_interval=50,
            ),
        )
        run(
            client,
            dict(
                operation="openmm.resume",
                parent_job_id=segment["id"],
                steps=500,
                report_interval=50,
            ),
        )


if __name__ == "__main__":
    main()
