"""Test actual remote execution using 1CRN, without modifying server configuration."""

import argparse
import json
from pathlib import Path

from molbridge.client import Client


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--require-gpu",
        action="store_true",
        help="Require CUDA for both native workloads",
    )
    args = parser.parse_args()
    pdb = (Path(__file__).resolve().parents[1] / "tests/data/1CRN.pdb").read_text()
    failed = False
    with Client() as client:
        for task in [
            dict(operation="openmm.energy", add_hydrogens=True, forces=True),
            dict(operation="tmol.score", gradients=True),
        ]:
            try:
                job = client.submit(task | {"pdb": pdb})
                data = client.wait(job["id"])
                summary = data["summary"]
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
                            **{
                                k: v
                                for k, v in summary.items()
                                if k
                                in {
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
