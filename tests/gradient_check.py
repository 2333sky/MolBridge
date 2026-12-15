"""Optional CPU central differences on a fixed, fully built TMOL pose."""

import csv
import io
import tempfile
from pathlib import Path

import tmol
import torch

from molbridge.packing import score_with_gradients
from molbridge.tmol_engine import labels_for


def main():
    device = torch.device("cpu")
    pdb = Path("tests/data/1UBQ.pdb").read_text()
    pose = tmol.pose_stack_from_file(
        io.StringIO(pdb), "pdb", device=device, packer_seed=42
    )
    function = tmol.beta2016_score_function(device=device)
    score = function.render_whole_pose_scoring_module(pose)
    labels = labels_for(pose)
    with tempfile.TemporaryDirectory() as folder:
        score_with_gradients(pose, function, labels, Path(folder))
        with (Path(folder) / "gradients.csv").open() as stream:
            dx = {r["atom"]: float(r["dx_score_per_A"]) for r in csv.DictReader(stream)}
    # Do not reload rounded PDBs or optimize hydrogens between perturbations.
    step = 0.002
    for residue, atom in [("A:1", "N"), ("A:6", "CG"), ("A:73", "CA")]:
        i = labels.index(residue)
        idx = (
            pose.block_coord_offset[0, i].item()
            + pose.block_type(0, i).atom_to_idx[atom]
        )
        plus, minus = pose.coords.clone(), pose.coords.clone()
        plus[0, idx, 0] += step
        minus[0, idx, 0] -= step
        difference = (score(plus) - score(minus)).item() / (2 * step)
        label = residue + ":" + atom
        print(label, difference, dx[label])
        assert abs(difference - dx[label]) < 0.05


if __name__ == "__main__":
    main()
