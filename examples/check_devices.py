"""Test actual remote execution using 1CRN, without modifying server configuration."""

import argparse
import json
from pathlib import Path
from time import perf_counter

from molbridge.client import Client


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--require-gpu",
        action="store_true",
        help="Require CUDA for both native workloads",
    )
    parser.add_argument(
        "--benchmark-steps",
        type=int,
        default=0,
        help="After device checks, run one explicit-solvent MD segment and one continuation of this length.",
    )
    args = parser.parse_args()
    if not 0 <= args.benchmark_steps <= 10_000_000:
        parser.error("Expected 0 to 10000000 steps")
    pdb = (Path(__file__).resolve().parents[1] / "tests/data/1CRN.pdb").read_text()
    failed = False
    with Client() as client:
        tasks = [
            dict(operation="openmm.energy", pdb=pdb, add_hydrogens=True, forces=True),
            dict(operation="tmol.score", pdb=pdb, gradients=True),
        ]
        if args.benchmark_steps:
            tasks.append(
                dict(
                    operation="openmm.md",
                    pdb=pdb,
                    add_hydrogens=True,
                    solvent="tip3p",
                    minimize_iterations=100,
                    steps=args.benchmark_steps,
                    measurements=[["A:1:CA", "A:2:CA"]],
                )
            )
        for task in tasks:
            if failed and task["operation"] in {"openmm.md", "openmm.resume"}:
                break
            try:
                started = perf_counter()
                job = client.submit(task)
                data = client.wait(job["id"])
                elapsed = perf_counter() - started
                summary = data["summary"]
                if task["operation"] == "openmm.md":
                    tasks.append(
                        dict(
                            operation="openmm.resume",
                            parent_job_id=job["id"],
                            steps=args.benchmark_steps,
                        )
                    )
                gpu = summary.get("platform") == "CUDA" or (
                    summary.get("device", "").startswith("cuda")
                    and bool(summary.get("gpu_name"))
                )
                failed |= args.require_gpu and not gpu
                print(
                    json.dumps(
                        {
                            "job": job["id"],
                            "operation": job["operation"],
                            "engine_version": data["engine_version"],
                            "cuda": bool(gpu),
                            "client_wall_s": elapsed,
                            **{
                                k: v
                                for k, v in summary.items()
                                if k
                                in {
                                    "engine_wall_s",
                                    "molbridge_version",
                                    "sampling_s",
                                    "sampling_ns_day",
                                    "torch_peak_allocated_bytes",
                                    "start_step",
                                    "end_step",
                                    "frames",
                                    "device",
                                    "torch",
                                    "gpu_name",
                                    "cuda_runtime",
                                    "platform",
                                    "platform_properties",
                                    "score",
                                    "potential_kj_mol",
                                    "atoms",
                                }
                            },
                        }
                    )
                )
            except Exception as exc:
                print(json.dumps({"operation": task["operation"], "error": str(exc)}))
                failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
