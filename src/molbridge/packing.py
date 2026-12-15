"""Scoped TMOL PackerTask edits and kinematic side-chain relaxation."""

import csv

from .models import select


def mask_for(pose, indices):
    import torch

    mask = torch.zeros_like(pose.block_type_ind, dtype=torch.bool)
    mask[0, indices] = True
    return mask


def expand_shell(pose, mask, radius):
    """Any modeled atom including H, relative to the initial selected residues."""
    import torch

    block = torch.repeat_interleave(
        torch.arange(pose.max_n_blocks, device=pose.device), pose.n_ats_per_block[0]
    )
    coords = pose.coords[0, : len(block)]
    centers = coords[mask[0, block]]
    expanded = mask.clone()
    for chunk in centers.split(128):
        neighbors = (
            torch.cdist(
                chunk, coords, compute_mode="donot_use_mm_for_euclid_dist"
            ).amin(0)
            <= radius
        )
        expanded[0, block[neighbors]] = True
    return expanded


def chi_min(pose, function, mask, steps):
    import tmol
    import torch

    tree = tmol.FoldForest.reasonable_fold_forest(pose)
    moves = tmol.MoveMap.from_pose_stack(pose)
    moves.set_move_all_sc_tors_for_blocks(mask)
    candidate = tmol.run_kin_min(
        pose, function, tree, moves, optimizer_kwargs={"max_iter": steps}
    )
    # Internal-coordinate reconstruction can introduce float32 roundoff outside the selection.
    fixed = ~torch.repeat_interleave(mask[0], pose.n_ats_per_block[0])
    with torch.no_grad():
        candidate.coords[0, fixed] = pose.coords[0, fixed]
    return candidate


def pack(job, pose, function, labels, progress):
    import tmol
    import torch
    from tmol.pack import (
        FixedAAChiSampler,
        IncludeCurrentSampler,
        create_dunbrack_sampler_from_database,
    )

    targets = {}
    for change in job.replacements:
        i = select(labels, [change.residue])[0]
        block = pose.block_type(0, i)
        if block.name3 != change.expected or change.identity == change.expected:
            raise ValueError(
                f"Unexpected starting residue or unchanged identity at {change.residue}, found {block.name3}"
            )
        if block.name.split(":")[0] == "CYD":
            raise ValueError("Cannot substitute a disulfide-linked cysteine")
        targets[i] = change.identity
    selected = mask_for(
        pose,
        select(labels, None if job.repack_all else job.repack or []) + list(targets),
    )
    if job.shell_angstrom:
        selected = expand_shell(pose, selected, job.shell_angstrom)
    for i in range(len(labels)):
        if pose.block_type(0, i).name.split(":")[0] == "CYD":
            if job.repack and labels[i] in job.repack:
                raise ValueError(
                    "Cannot independently repack a disulfide-linked cysteine"
                )
            selected[0, i] = False
    indices = torch.where(selected[0])[0].tolist()
    if not indices:
        raise ValueError("No packable residues")
    progress("pack")
    task = tmol.PackerTask(pose, tmol.PackerPalette())
    task.disable_packing_by_block_mask(~selected)
    task.restrict_to_repacking(~mask_for(pose, list(targets)))
    for i, identity in targets.items():
        task.restrict_absent_name3s({identity}, mask_for(pose, [i]))
    task.add_conformer_sampler(
        create_dunbrack_sampler_from_database(
            tmol.ParameterDatabase.get_default(), device=pose.device
        )
    )
    task.add_conformer_sampler(FixedAAChiSampler())
    task.add_conformer_sampler(IncludeCurrentSampler())
    edited = tmol.pack_rotamers(pose, function, task, seed=job.seed)
    for i, label in enumerate(labels):
        if edited.block_type(0, i).name3 != targets.get(i, pose.block_type(0, i).name3):
            raise ValueError(f"Packer did not produce requested identity at {label}")
    if job.chi_iterations:
        progress("chi")
        edited = chi_min(edited, function, selected, job.chi_iterations)
    return edited, [labels[i] for i in indices]


def score_with_gradients(pose, function, labels, out):
    import torch

    coords = pose.coords.detach().clone().requires_grad_(True)
    terms = function.render_whole_pose_scoring_module(pose)(coords, sum_terms=False)[
        :, 0
    ]
    total = terms.sum()
    (grad,) = torch.autograd.grad(total, coords)
    if not torch.isfinite(grad).all():
        raise ValueError("Invalid TMOL derivative")
    values = grad[0].tolist()
    offsets = pose.block_coord_offset[0].tolist()
    with (out / "gradients.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["atom", "dx_score_per_A", "dy_score_per_A", "dz_score_per_A"])
        for i, label in enumerate(labels):
            for j, atom in enumerate(pose.block_type(0, i).atoms):
                writer.writerow([label + ":" + atom.name, *values[offsets[i] + j]])
    return terms.detach(), torch.linalg.vector_norm(grad, dim=-1).max().item()
