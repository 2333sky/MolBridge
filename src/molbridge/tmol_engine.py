"""TMOL protocol adapter. All native imports stay inside the worker."""

import csv
import io
import json
import os
import random

from .inspection import inspect_pdb
from .models import Batch, Cartesian, Pack, Relax, Score, select
from .packing import chi_min, mask_for, pack, score_with_gradients


def labels_for(pose):
    info = pose.pdb_info
    labels = [
        f"{str(c).strip()}:{n}{str(i or '').strip()}"
        for c, n, i in zip(
            info.chain_labels[0],
            info.residue_labels[0],
            info.residue_insertion_codes[0],
            strict=True,
        )
    ]
    select(labels, None)
    return labels


def decompose(pose, function, labels, total, top, interaction=None, per_residue=True):
    import torch

    n = len(labels)
    if n > 1024:
        raise ValueError("Pair decomposition limited to 1024 residues")
    with torch.no_grad():
        module = function.render_block_pair_scoring_module(pose)
        result = {}
        if interaction:
            left = select(labels, interaction.left)
            right = select(labels, interaction.right)
            # The score matrix is directed. Exclude self and within-group terms.
            indices = torch.tensor(
                [(i, j) for i in left for j in right],
                dtype=torch.long,
                device=pose.device,
            )
            indices = torch.cat((indices, indices.flip(1)))
            terms = module.score_interactions(pose.coords, indices, sum_terms=False)[
                :, 0
            ].double()
            result["interaction"] = {
                "residue_pairs": len(left) * len(right),
                "score": terms.sum().item(),
                "weighted_terms": {
                    key.name: v
                    for key, v in zip(
                        function.all_score_types(), terms.tolist(), strict=True
                    )
                },
            }
            if not (top or per_residue):
                return result
        matrix = module(pose.coords)[0].double()
        if interaction:
            selected = matrix[indices[:, 0], indices[:, 1]].sum().item()
            difference = abs(selected - result["interaction"]["score"])
            if difference > 0.005 + abs(selected) * 1e-4:
                raise ValueError("Selected interaction disagrees with pair matrix")
        if (
            not torch.isfinite(matrix).all()
            or abs(matrix.sum().item() - total) > 0.005 + abs(total) * 1e-4
        ):
            raise ValueError("Block-pair scores inconsistent with whole-pose score")
        # Some terms are directional. Split both directions equally across endpoints.
        pairs = matrix + matrix.T
        scores = (pairs.sum(1) / 2).tolist()
        result["residues"] = [
            {"id": label, "type": pose.block_type(0, i).name, "score": scores[i]}
            for i, label in enumerate(labels)
        ]
        if top:
            ij = torch.triu_indices(n, n, 1, device=pairs.device)
            values = pairs[ij[0], ij[1]]
            order = values.abs().topk(min(top, values.numel())).indices
            result["pairs"] = [
                {"i": labels[i], "j": labels[j], "score": v}
                for (i, j), v in zip(
                    ij[:, order].T.tolist(), values[order].tolist(), strict=True
                )
                if v
            ]
        return result


def tmol_task(job, out, progress, parent):
    import tmol
    import torch

    device = torch.device(os.getenv("TMOL_DEVICE", "cpu"))
    if device.type == "cuda":
        if not torch.cuda.is_available() or not tmol.has_cuda():
            raise RuntimeError(
                "CUDA requested but PyTorch or TMOL CUDA runtime unavailable"
            )
        torch.cuda.set_device(
            device.index if device.index is not None else torch.cuda.current_device()
        )
        torch.cuda.reset_peak_memory_stats(device)
    random.seed(job.seed)
    torch.manual_seed(job.seed)

    fmt = getattr(job, "format", "pdb")

    def load(text):
        if fmt == "cif":
            from .cif import read_cif
            from .inspection import inspect_records

            records, _ = read_cif(text)
            audit = inspect_records(records)
            if audit["other_residues"]:
                raise ValueError("Unsupported chemical components")
        else:
            audit = inspect_pdb(text)
        if audit["suspect_peptide_bonds"] or audit["missing_backbone"]:
            raise ValueError(
                "Check backbone completeness and chain boundaries with /v1/inspect"
            )
        pose = tmol.pose_stack_from_file(
            io.StringIO(text),
            fmt,
            device=device,
            optimize_hydrogens=job.optimize_hydrogens,
            packer_seed=job.seed,
        )
        if pose.coords.device.type != device.type or (
            device.type == "cuda"
            and pose.coords.device.index != torch.cuda.current_device()
        ):
            raise RuntimeError("TMOL coordinate tensor placed on unexpected device")
        if fmt == "cif" and (
            labels_for(pose) != list(records)
            or any(
                pose.block_type(0, i).name3 != r["name"]
                for i, r in enumerate(records.values())
            )
        ):
            raise ValueError("TMOL did not preserve mmCIF author identifiers")
        if pose.max_n_blocks != audit["residues"]:
            raise ValueError(
                "TMOL changed the residue count. Check water, ions and unsupported residues"
            )
        if not torch.isfinite(pose.coords).all():
            raise ValueError("Nonfinite coordinates")
        return pose

    progress("build")
    function = tmol.beta2016_score_function(device=device)
    result = {
        "function": "beta2016",
        "device": str(device),
        "torch": str(torch.__version__),
    }
    if device.type == "cuda":
        result["gpu_name"] = torch.cuda.get_device_name(device)
        result["cuda_runtime"] = torch.version.cuda
    if isinstance(job, Batch):
        # Sort and split by padded cost, then restore the caller's ordering.
        poses = [load(text) for text in job.pdb]
        pending = sorted(range(len(poses)), key=lambda i: poses[i].max_n_atoms)
        rows = [None] * len(poses)
        while pending:
            indices = [pending.pop()]
            largest = poses[indices[0]].max_n_atoms
            while (
                pending
                and largest <= 2 * poses[pending[-1]].max_n_atoms
                and (len(indices) + 1) * largest <= 32000
            ):
                indices.append(pending.pop())
            batch = (
                tmol.PoseStackBuilder.from_poses([poses[i] for i in indices])
                if len(indices) > 1
                else poses[indices[0]]
            )
            with torch.no_grad():
                terms = function.render_whole_pose_scoring_module(batch)(
                    batch.coords, sum_terms=False
                )
            for i, row in zip(indices, terms.T.tolist(), strict=True):
                rows[i] = row
            progress("score", len(rows) - len(pending), len(rows))
        result["scores"] = [sum(row) for row in rows]
        result["weighted_terms"] = {
            key.name: values
            for key, values in zip(function.all_score_types(), zip(*rows), strict=True)
        }
        if device.type == "cuda":
            result["torch_peak_allocated_bytes"] = torch.cuda.max_memory_allocated(
                device
            )
        return result

    pose = load(job.pdb)
    labels = labels_for(pose)
    if isinstance(job, (Cartesian, Relax, Pack)):
        # Decompose the same initial evaluation for revision comparisons.
        with torch.no_grad():
            initial = function.render_whole_pose_scoring_module(pose)(
                pose.coords, sum_terms=False
            )[:, 0]
        result["initial_score"] = initial.sum().item()
        result["initial_weighted_terms"] = {
            key.name: value
            for key, value in zip(
                function.all_score_types(), initial.tolist(), strict=True
            )
        }
        del initial
        if isinstance(job, Pack):
            pose, result["packed_residues"] = pack(
                job, pose, function, labels, progress
            )
        elif isinstance(job, Cartesian):
            progress("minimize")
            selected = mask_for(pose, select(labels, job.movable_residues))
            if job.space == "chi":
                pose = chi_min(pose, function, selected, job.max_iterations)
            else:
                mask = torch.repeat_interleave(selected[0], pose.n_ats_per_block[0])[
                    None, :
                ]
                pose = tmol.run_cart_min(
                    pose,
                    function,
                    coord_mask=mask,
                    optimizer_kwargs={"max_iter": job.max_iterations},
                )
        else:
            progress("relax")
            pose = tmol.fast_relax(
                pose,
                function,
                num_repeats=job.repeats,
                minimizer=tmol.CartesianRelaxMinimizer(
                    max_iter=job.iterations_per_stage
                ),
            )
        if labels_for(pose) != labels:
            raise ValueError("Residue mapping changed during optimization")
    progress("score")
    if isinstance(job, Score) and job.gradients:
        terms, result["max_gradient_score_per_angstrom"] = score_with_gradients(
            pose, function, labels, out
        )
    else:
        with torch.no_grad():
            terms = function.render_whole_pose_scoring_module(pose)(
                pose.coords, sum_terms=False
            )[:, 0]
    result["weighted_terms"] = {
        key.name: value
        for key, value in zip(function.all_score_types(), terms.tolist(), strict=True)
    }
    result["score"] = terms.sum().item()
    result["atoms"] = int(pose.real_atoms.sum())
    if isinstance(job, Score) and (job.per_residue or job.top_pairs or job.interaction):
        result.update(
            decompose(
                pose,
                function,
                labels,
                result["score"],
                job.top_pairs,
                job.interaction,
                job.per_residue,
            )
        )
        for name in ("residues", "pairs"):
            rows = result.get(name)
            if rows:
                with (out / f"{name}.csv").open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
    if not torch.isfinite(pose.coords).all():
        raise ValueError("Invalid coordinates")
    if device.type == "cuda":
        result["torch_peak_allocated_bytes"] = torch.cuda.max_memory_allocated(device)
    output = job.output_format or fmt
    result[output] = tmol.file_from_pose_stack(pose, file_format=output)
    if output == "cif":
        from .cif import read_cif

        if fmt == "cif":
            before, mapping = read_cif(job.pdb)
        else:
            from .geometry import atoms

            before = {
                k.rsplit(":", 1)[0]: {"name": v[0]} for k, v in atoms(job.pdb).items()
            }
            mapping = {"format": "pdb", "residues": list(before)}
        after, output_mapping = read_cif(result[output])
        expected = {k: v["name"] for k, v in before.items()}
        if isinstance(job, Pack):
            expected.update({r.residue: r.identity for r in job.replacements})
        if (
            expected != {k: v["name"] for k, v in after.items()}
            or list(after) != labels
        ):
            raise ValueError("Output residue identity mismatch")

        (out / "mapping.json").write_text(
            json.dumps(
                {"input": mapping, "output": output_mapping, "pose_order": labels}
            )
        )
    return result
