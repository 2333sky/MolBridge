"""Explicit edits on the OpenMM bond graph. No force field required."""

import io
import math

from .geometry import measure
from .models import Rotate, SetAtom, select


def residue_id(res):
    return f"{res.chain.id.strip()}:{res.id}{res.insertionCode.strip()}"


def atom_index(topology):
    labels = [f"{residue_id(atom.residue)}:{atom.name}" for atom in topology.atoms()]
    if len(set(labels)) != len(labels):
        raise ValueError("Ambiguous atom labels")
    return {key: i for i, key in enumerate(labels)}


def lookup(index, names):
    for name in names:
        if name not in index:
            raise ValueError(f"Unknown atom {name}")
    return [index[name] for name in names]


def rotate(xyz, bonds, indices, target):
    import numpy as np

    a, b, c, d = indices
    if len(set(indices)) != 4 or any(
        j not in bonds[i] for i, j in zip(indices, indices[1:])
    ):
        raise ValueError("Torsion requires four distinct consecutive bonded atoms")
    # Cut only the central edge. Cycles have no independent rotating component.
    pending = [c]
    side = set()
    while pending:
        i = pending.pop()
        if i in side:
            continue
        if i == b:
            raise ValueError("Cannot rotate a ring or cross-linked bond")
        side.add(i)
        pending.extend(j for j in bonds[i] if (i, j) != (c, b))
    theta = math.radians(target - measure(xyz[indices]))
    axis = xyz[c] - xyz[b]
    axis /= np.linalg.norm(axis)
    group = sorted(side)
    rel = xyz[group] - xyz[b]
    xyz[group] = (
        xyz[b]
        + rel * math.cos(theta)
        + np.cross(axis, rel) * math.sin(theta)
        + np.outer(rel @ axis, axis) * (1 - math.cos(theta))
    )
    return measure(xyz[indices])


def repair(model, platform, seed):
    from openmm import app
    from pdbfixer import PDBFixer

    stream = io.StringIO()
    app.PDBFile.writeFile(model.topology, model.positions, stream, keepIds=True)
    stream.seek(0)
    fixer = PDBFixer(pdbfile=stream, platform=platform)
    # Only rebuild known residue templates. Never fetch remote CCD or insert entire residues.
    unknown = {
        r.name for r in fixer.topology.residues() if r.name not in fixer.templates
    }
    if unknown:
        raise ValueError(f"No local repair templates for {sorted(unknown)[:10]}")
    fixer.missingResidues = {}
    fixer.findMissingAtoms()
    fixer.addMissingAtoms(seed=seed)
    return app.Modeller(fixer.topology, fixer.positions)


def edit(job, platform, progress):
    import numpy as np
    from openmm import app, unit

    from .inspection import inspect_pdb

    progress("edit")
    audit = inspect_pdb(job.pdb)
    if audit["suspect_peptide_bonds"] and (
        job.repair_missing_heavy or any(isinstance(m, Rotate) for m in job.moves)
    ):
        raise ValueError("Separate chain gaps before repair or torsion edits")
    pdb = app.PDBFile(io.StringIO(job.pdb))
    model = app.Modeller(pdb.topology, pdb.positions)
    if model.topology.getNumAtoms() != audit["atoms"]:
        raise ValueError("OpenMM changed the input atom count")
    if job.keep_chains:
        chains = list(model.topology.chains())
        # A TER may put protein, cofactors and waters in separate OpenMM chains with the same PDB chain ID.
        names = {c.id.strip() for c in chains}
        if not set(job.keep_chains) <= names or len(set(job.keep_chains)) != len(
            job.keep_chains
        ):
            raise ValueError("Unknown or duplicate PDB chain")
        chosen = {c.index for c in chains if c.id.strip() in job.keep_chains}
        if any(
            (a.residue.chain.index in chosen) != (b.residue.chain.index in chosen)
            for a, b in model.topology.bonds()
        ):
            raise ValueError("Chain extraction would sever a covalent bond")
        model.delete([c for i, c in enumerate(chains) if i not in chosen])
    if job.remove_residues:
        residues = list(model.topology.residues())
        removed = {
            residues[i]
            for i in select([residue_id(r) for r in residues], job.remove_residues)
        }
        if any(
            (a.residue in removed) != (b.residue in removed)
            for a, b in model.topology.bonds()
        ):
            raise ValueError("Deletion would sever a covalent bond")
        model.delete(removed)
    if job.delete_water:
        model.deleteWater()
    if not model.topology.getNumAtoms():
        raise ValueError("Edit would remove all atoms")
    if job.repair_missing_heavy:
        progress("repair")
        model = repair(model, platform, job.seed)
    index = atom_index(model.topology)
    xyz = np.asarray(model.positions.value_in_unit(unit.angstrom), dtype=float).copy()
    bonds = [set() for _ in xyz]
    for a, b in model.topology.bonds():
        bonds[a.index].add(b.index)
        bonds[b.index].add(a.index)
    applied = []
    for move in job.moves:
        if isinstance(move, Rotate):
            actual = rotate(xyz, bonds, lookup(index, move.atoms), move.degrees)
            applied.append({"kind": "torsion", "degrees": actual})
        elif isinstance(move, SetAtom):
            xyz[lookup(index, [move.atom])[0]] = move.xyz_angstrom
            applied.append({"kind": "position"})
        else:
            group = {
                atom.index
                for atom in model.topology.atoms()
                if atom.residue.chain.id.strip() == move.chain
            }
            if not group or any(bonds[i] - group for i in group):
                raise ValueError("Unknown or covalently connected chain")
            xyz[sorted(group)] += move.delta_angstrom
            applied.append({"kind": "translate", "count": len(group)})
    if not np.isfinite(xyz).all() or xyz.min() <= -999.9995 or xyz.max() >= 9999.9995:
        raise ValueError("Coordinates outside PDB range")
    output = io.StringIO()
    if not (
        job.keep_chains
        or job.remove_residues
        or job.delete_water
        or job.repair_missing_heavy
    ):
        # Preserve occupancy, B factors, atom serials, CONECT and non-coordinate records.
        original = np.asarray(pdb.positions.value_in_unit(unit.angstrom))
        row = 0
        for line in job.pdb.splitlines(keepends=True):
            if line[:6].strip() in ("ATOM", "HETATM"):
                if not np.allclose(
                    original[row],
                    [float(line[i : i + 8]) for i in (30, 38, 46)],
                    atol=1e-6,
                    rtol=0,
                ):
                    raise ValueError("OpenMM changed atom order")
                if not np.array_equal(original[row], xyz[row]):
                    line = (
                        line[:30] + "".join(f"{v:8.3f}" for v in xyz[row]) + line[54:]
                    )
                row += 1
            output.write(line)
    else:
        app.PDBFile.writeFile(model.topology, xyz * unit.angstrom, output, keepIds=True)
    return {
        "atoms": len(xyz),
        "moves": applied,
        "pdb": output.getvalue(),
        "minimized": False,
    }
