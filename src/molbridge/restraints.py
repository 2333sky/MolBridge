"""Typed geometry biases. Angles use degrees at the API boundary, radians in forces."""

import math

from .editing import atom_index, lookup, residue_id
from .geometry import measure
from .models import select


def add_biases(system, topology, job):
    import openmm as mm

    index = atom_index(topology)
    periodic = system.usesPeriodicBoundaryConditions()
    if job.anchors:
        force = mm.CustomExternalForce("0.5*spring*((x-x0)^2+(y-y0)^2+(z-z0)^2)")
        force.setName("PositionTargets")
        for name in ("spring", "x0", "y0", "z0"):
            force.addPerParticleParameter(name)
        for point in job.anchors:
            force.addParticle(
                lookup(index, [point.atom])[0],
                [point.k_kj_mol_nm2, *[v / 10 for v in point.xyz_angstrom]],
            )
        system.addForce(force)
    if not job.biases:
        return
    bonds = mm.HarmonicBondForce()
    angles = mm.HarmonicAngleForce()
    torsions = mm.CustomTorsionForce(
        "0.5*spring*atan2(sin(theta-target),cos(theta-target))^2"
    )
    torsions.addPerTorsionParameter("spring")
    torsions.addPerTorsionParameter("target")
    for bias in job.biases:
        ids = lookup(index, bias.atoms)
        if len(ids) == 2:
            bonds.addBond(*ids, bias.target / 10, bias.k)
        elif len(ids) == 3:
            angles.addAngle(*ids, math.radians(bias.target), bias.k)
        else:
            torsions.addTorsion(*ids, [bias.k, math.radians(bias.target)])
    for force, count, name in [
        (bonds, bonds.getNumBonds(), "DistanceTargets"),
        (angles, angles.getNumAngles(), "AngleTargets"),
        (torsions, torsions.getNumTorsions(), "TorsionTargets"),
    ]:
        if count:
            force.setUsesPeriodicBoundaryConditions(periodic)
            force.setName(name)
            system.addForce(force)


def freeze_outside(system, topology, labels):
    import openmm as mm

    residues = list(topology.residues())
    chosen = select([residue_id(r) for r in residues], labels)
    free = {a.index for i in chosen for a in residues[i].atoms()}
    for i in range(system.getNumParticles()):
        if i not in free:
            system.setParticleMass(i, 0)
    # Drop constraints between two immutable particles; do not change the movable model.
    for i in reversed(range(system.getNumConstraints())):
        a, b, _ = system.getConstraintParameters(i)
        if a not in free and b not in free:
            system.removeConstraint(i)
        elif (a in free) != (b in free):
            raise ValueError("Selection splits a constrained pair")
    for i in reversed(range(system.getNumForces())):
        if isinstance(system.getForce(i), mm.CMMotionRemover):
            system.removeForce(i)
    return len(free)


def observation_indices(topology, groups):
    if not groups:
        return []
    index = atom_index(topology)
    return [lookup(index, names) for names in groups]


def observe(topology, state, groups):
    import numpy as np
    from openmm import unit

    xyz = state.getPositions(asNumpy=True).value_in_unit(unit.angstrom)
    # addSolvent makes a cube. Isotropic barostat updates preserve its shape.
    box = None
    if topology.getPeriodicBoxVectors() is not None:
        box = np.diag(
            state.getPeriodicBoxVectors(asNumpy=True).value_in_unit(unit.angstrom)
        )
    values = []
    for indices in groups:
        points = xyz[indices]
        if box is not None:
            increments = np.diff(points, axis=0)
            increments -= box * np.rint(increments / box)
            points = np.vstack([np.zeros(3), np.cumsum(increments, axis=0)])
        values.append(measure(points))
    return values
