"""Persistent isolated worker. One JSON command at a time, no user paths."""

import gc
import hashlib
import json
import os
import sys
import time
from importlib.metadata import version
from pathlib import Path

from .engines import ENGINES
from .geometry import write_changes
from .models import Edit, Frame, Pack, Resume, TMol, schema


def describe(path):
    with path.open("rb") as f:
        return {
            "bytes": path.stat().st_size,
            "sha256": hashlib.file_digest(f, "sha256").hexdigest(),
        }


def run(command, send):
    out = Path(command["out"])
    job = schema.validate_json(command["payload"])
    parent = None
    if isinstance(job, (Resume, Frame)):
        parent = out.parent / job.parent_job_id
        files = (
            ("preview.pdb", "observables.csv", "trajectory.dcd", "protocol.json")
            if isinstance(job, Frame)
            else (
                "system.xml",
                "integrator.xml",
                "protocol.json",
                "final.pdb",
                "restart.chk",
            )
        )
        for name in files:
            if describe(parent / name) != command["manifest"][name]:
                raise ValueError("Parent artifact integrity failure: " + name)
    last = 0

    def progress(stage, completed=None, total=None):
        nonlocal last
        now = time.monotonic()
        if completed and completed != total and now - last < 0.25:
            return
        last = now
        send({"progress": {"stage": stage, "completed": completed, "total": total}})

    engine = job.operation.split(".")[0]
    started = time.perf_counter()
    result = ENGINES[engine](job, out, progress, parent)
    result["engine_wall_s"] = time.perf_counter() - started
    result["molbridge_version"] = version("molbridge")
    if isinstance(job, TMol):
        (out / f"original.{job.format}").write_text(job.pdb)
        output = job.output_format or job.format
        if isinstance(job, Pack):
            result["changes"] = write_changes(
                job.pdb, result[output], out, job.format, output
            )
        if output == "cif":
            (out / "final.cif").write_text(result.pop("cif"))
    elif isinstance(job, Edit):
        result["changes"] = write_changes(job.pdb, result["pdb"], out)
        (out / "original.pdb").write_text(job.pdb)
    if "pdb" in result:
        (out / "final.pdb").write_text(result["pdb"])
    (out / "result.json").write_text(json.dumps(result, allow_nan=False))
    summary = {
        k: v
        for k, v in result.items()
        if k
        not in {
            "pdb",
            "forces_kj_mol_nm",
            "residues",
            "pairs",
            "variants",
            "disulfides",
        }
    }
    return {
        "summary": summary,
        "artifacts": {p.name: describe(p) for p in out.iterdir()},
    }


def main():
    # Native code can write to stdout even when sys.stdout is redirected.
    channel = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)

    def send(event):
        print(json.dumps(event, allow_nan=False), file=channel, flush=True)

    for line in sys.stdin.buffer:
        try:
            send(run(json.loads(line), send))
            gc.collect()
        except Exception as exc:
            send({"error": f"{type(exc).__name__}: {exc}"[:600]})
            return


if __name__ == "__main__":
    main()
