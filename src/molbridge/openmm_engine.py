"""Amber protein protocols. No native modules imported by the API process."""

import csv
import io
import json
import math
import os
import random
import time
from collections import Counter
from contextlib import nullcontext

from .amber import load_topology
from .editing import edit, residue_id
from .inspection import inspect_pdb
from .models import (
    AmberTopology,
    Bias,
    Dynamics,
    Edit,
    Energy,
    Minimize,
    Resume,
    select,
)
from .restraints import add_biases, freeze_outside, observation_indices, observe


def alpha_carbons(topology):
    return [a for a in topology.atoms() if a.name == "CA" and a.element.symbol == "C"]


def restrain(system, model, options):
    import openmm as mm
    from openmm import unit

    atoms = alpha_carbons(model.topology)
    indices = select([residue_id(a.residue) for a in atoms], options.residues)
    if not indices:
        raise ValueError("No alpha carbons for restraint")
    force = mm.CustomExternalForce("0.5*k*((x-x0)^2+(y-y0)^2+(z-z0)^2)")
    force.addGlobalParameter("k", options.k_kj_mol_nm2)
    for name in ("x0", "y0", "z0"):
        force.addPerParticleParameter(name)
    for idx in indices:
        i = atoms[idx].index
        force.addParticle(i, model.positions[i].value_in_unit(unit.nanometer))
    system.addForce(force)
    return len(indices)


def prepare(job, platform, progress):
    import numpy as np
    import openmm as mm
    from openmm import app, unit

    audit = inspect_pdb(job.pdb)
    if audit["suspect_peptide_bonds"]:
        raise ValueError(
            "Suspect peptide bond. Inspect gaps and separate chains before parameterization"
        )
    random.seed(job.seed)
    pdb = app.PDBFile(io.StringIO(job.pdb))
    model = app.Modeller(pdb.topology, pdb.positions)
    if model.topology.getNumAtoms() != audit["atoms"]:
        raise ValueError("OpenMM changed the input atom count while parsing")
    # A crystallographic cell does not define a solvated simulation box.
    model.topology.setPeriodicBoxVectors(None)
    amber = isinstance(job.forcefield, AmberTopology)
    if amber:
        ff = load_topology(job.forcefield.amber_sha256, model.topology)
        files = ["prmtop:" + job.forcefield.amber_sha256]
    else:
        files = [
            {
                "amber14-all": "amber14-all.xml",
                "amber19-all": "amber19-all.xml",
                "ff14SB": "amber14/protein.ff14SB.xml",
                "ff19SB": "amber19/protein.ff19SB.xml",
            }[job.forcefield]
        ]
        if job.water:
            files.append(
                (
                    "amber14"
                    if job.forcefield in ("ff14SB", "amber14-all")
                    else "amber19"
                )
                + "/tip3p.xml"
            )
        elif job.solvent != "vacuum":
            files.append(f"implicit/{job.solvent}.xml")
        ff = app.ForceField(*files)
    details = {"parameters": files, "input_atoms": model.topology.getNumAtoms()}
    if job.add_hydrogens:
        progress("hydrogens")
        residues = list(model.topology.residues())
        labels = [residue_id(r) for r in residues]
        requested = [None] * len(residues)
        for idx in select(labels, list(job.protonation)):
            requested[idx] = job.protonation[labels[idx]]
        variants = model.addHydrogens(
            ff, pH=job.ph, variants=requested, platform=platform
        )
        if any(
            wanted and wanted != got
            for wanted, got in zip(requested, variants, strict=True)
        ):
            raise ValueError("OpenMM did not honor protonation override")
        details["variants"] = {
            residue_id(r): v
            for r, v in zip(model.topology.residues(), variants, strict=True)
            if v
        }
    details["solute_atoms"] = model.topology.getNumAtoms()
    details["disulfides"] = [
        [residue_id(a.residue), residue_id(b.residue)]
        for a, b in model.topology.bonds()
        if a.name == b.name == "SG"
    ]
    kwargs = {"nonbondedMethod": app.NoCutoff}
    if job.water:
        progress("solvate")
        if any(r.name in {"HOH", "WAT", "NA", "CL"} for r in model.topology.residues()):
            raise ValueError("TIP3P preparation expects solute only")
        xyz = np.asarray(model.positions.value_in_unit(unit.nanometer))
        center = (xyz.min(0) + xyz.max(0)) / 2
        width = max(
            2 * np.linalg.norm(xyz - center, axis=1).max() + job.water.padding_nm,
            2 * job.water.padding_nm,
        )
        if width > 8.0 or width <= 2 * job.water.cutoff_nm:
            raise ValueError("Solvent box must exceed twice cutoff and be <=8 nm")
        model.addSolvent(
            ff,
            model="tip3p",
            padding=job.water.padding_nm * unit.nanometer,
            ionicStrength=job.water.salt_molar * unit.molar,
            neutralize=True,
        )
        details["solvent_counts"] = dict(
            Counter(
                r.name
                for r in model.topology.residues()
                if r.name in {"HOH", "NA", "CL"}
            )
        )
        kwargs = dict(
            nonbondedMethod=app.PME,
            nonbondedCutoff=job.water.cutoff_nm * unit.nanometer,
        )
    if model.topology.getNumAtoms() > 60000:
        raise ValueError("Prepared system exceeds 60000 atoms")
    progress("parameterize")
    md = isinstance(job, Dynamics)
    kwargs["constraints"] = app.HBonds if md else None
    if amber:
        solvent = {"vacuum": None, "obc2": app.OBC2, "gbn2": app.GBn2}[job.solvent]
        system = ff.createSystem(implicitSolvent=solvent, **kwargs)
    else:
        system = ff.createSystem(model.topology, **kwargs)
    if getattr(job, "ca_restraint", None):
        details["restrained_ca"] = restrain(system, model, job.ca_restraint)
    if job.anchors or job.biases:
        add_biases(system, model.topology, job)
    if isinstance(job, Minimize) and job.movable_residues:
        details["movable_atoms"] = freeze_outside(
            system, model.topology, job.movable_residues
        )
    if md:
        if job.pressure_bar is not None:
            barostat = mm.MonteCarloBarostat(
                job.pressure_bar * unit.bar, job.temperature_k * unit.kelvin
            )
            barostat.setRandomNumberSeed(job.seed)
            system.addForce(barostat)
        integrator = mm.LangevinMiddleIntegrator(
            job.temperature_k * unit.kelvin,
            job.friction_per_ps / unit.picosecond,
            job.timestep_fs * unit.femtosecond,
        )
        integrator.setRandomNumberSeed(job.seed)
        details["protocol"] = job.model_dump(
            exclude={"pdb", "operation", "steps", "report_interval"}
        )
    else:
        integrator = mm.VerletIntegrator(1 * unit.femtosecond)
    if isinstance(job, Energy) and job.components:
        for i, force in enumerate(system.getForces()):
            force.setForceGroup(i)
    sim = app.Simulation(model.topology, system, integrator, platform)
    sim.context.setPositions(model.positions)
    return sim, details


def restart(parent, platform):
    import openmm as mm
    from openmm import app

    details = json.loads((parent / "protocol.json").read_text())
    details.pop("minimized_kj_mol", None)
    if details["platform"] != platform.getName() or details["openmm"] != mm.__version__:
        raise ValueError("Checkpoint requires the original OpenMM version and platform")
    # Files are created exclusively by this service and integrity-checked by the worker.
    topology = app.PDBFile(str(parent / "final.pdb")).topology
    system, integrator = [
        mm.XmlSerializer.deserialize((parent / file).read_text())
        for file in ("system.xml", "integrator.xml")
    ]
    sim = app.Simulation(topology, system, integrator, platform)
    sim.loadCheckpoint(str(parent / "restart.chk"))
    return sim, details


def aligned_ca(x, ref):
    """Proper Kabsch rotation on row vectors, with both sets centered."""
    import numpy as np

    x = x - x.mean(0)
    u, _, vt = np.linalg.svd(x.T @ ref)
    u[:, -1] *= np.linalg.det(u @ vt)
    return x @ u @ vt


def dynamics(sim, job, out, progress, result, biases):
    import numpy as np
    import openmm as mm
    from openmm import app, unit

    ctx = sim.context
    start = sim.currentStep
    interval = job.report_interval or math.ceil(job.steps / 100)
    frames = math.ceil(job.steps / interval)
    first = job.steps % interval or interval
    if (12 * result["atoms"] + 128) * frames > 256 * 1024**2:
        raise ValueError("DCD exceeds 256 MiB. Increase report_interval")
    if start + job.steps >= 2**31:
        raise ValueError("Cumulative step count exceeds DCD range")
    (out / "protocol.json").write_text(json.dumps(result, allow_nan=False))
    for name, value in [("system", sim.system), ("integrator", sim.integrator)]:
        (out / (name + ".xml")).write_text(mm.XmlSerializer.serialize(value))
    ca = alpha_carbons(sim.topology)
    indices = [a.index for a in ca]
    analyze = len(ca) >= 3

    def xyz(state):
        return state.getPositions(asNumpy=True).value_in_unit(unit.nanometer)

    if analyze:
        ref = xyz(ctx.getState(positions=True))[indices]
        ref -= ref.mean(0)
        mean, m2 = np.zeros_like(ref), np.zeros_like(ref)
    # addSolvent preserves all solute indices. Keep a light, unboxed topology for viewers.
    solute_count = result["solute_atoms"]
    preview = app.Modeller(sim.topology, ctx.getState(positions=True).getPositions())
    if solute_count < result["atoms"]:
        preview.delete([a for a in sim.topology.atoms() if a.index >= solute_count])
    preview.topology.setPeriodicBoxVectors(None)
    last_preview = -math.inf

    def publish(state):
        with (out / "preview.tmp").open("w") as f:
            f.write(f"REMARK 900 MOLBRIDGE STEP {sim.currentStep}\n")
            app.PDBFile.writeFile(
                preview.topology,
                state.getPositions(asNumpy=True)[:solute_count],
                f,
                keepIds=True,
            )
        (out / "preview.tmp").replace(out / "preview.pdb")

    progress("dynamics", 0, job.steps)
    with (
        (out / "trajectory.dcd").open("wb") as stream,
        (out / "biases.csv").open("w", newline="")
        if biases
        else nullcontext() as bias_file,
        (out / "observables.csv").open("w", newline="") as log,
    ):
        dcd = app.DCDFile(
            stream,
            sim.topology,
            sim.integrator.getStepSize(),
            firstStep=start + first,
            interval=interval,
        )
        if biases:
            bias_writer = csv.writer(bias_file)
            bias_writer.writerow(
                [
                    "step",
                    *[
                        f"{i + 1}_" + ("angstrom" if len(b) == 2 else "degree")
                        for i, b in enumerate(biases)
                    ],
                ]
            )
        writer = csv.writer(log)
        writer.writerow(
            [
                "step",
                "time_ps",
                "potential_kj_mol",
                "kinetic_kj_mol",
                "temperature_k",
                "volume_nm3",
                "ca_rmsd_nm",
            ]
        )
        samples = 0
        dof = (
            3 * sim.system.getNumParticles()
            - sim.system.getNumConstraints()
            - 3 * sum(isinstance(f, mm.CMMotionRemover) for f in sim.system.getForces())
        )
        for done in range(first, job.steps + 1, interval):
            sim.step(first if done == first else interval)
            state = ctx.getState(energy=True, positions=True)
            dcd.writeModel(
                state.getPositions(asNumpy=True),
                periodicBoxVectors=state.getPeriodicBoxVectors(),
            )
            if time.monotonic() - last_preview >= 1 or done == job.steps:
                publish(state)
                last_preview = time.monotonic()
            samples += 1
            rmsd = None
            if analyze:
                fit = aligned_ca(xyz(state)[indices], ref)
                rmsd = np.sqrt(np.mean(np.sum((fit - ref) ** 2, axis=1)))
                delta = fit - mean
                mean += delta / samples
                m2 += delta * (fit - mean)
            row = [
                sim.currentStep,
                state.getTime().value_in_unit(unit.picosecond),
                state.getPotentialEnergy().value_in_unit(unit.kilojoules_per_mole),
                state.getKineticEnergy().value_in_unit(unit.kilojoules_per_mole),
                (
                    2 * state.getKineticEnergy() / (dof * unit.MOLAR_GAS_CONSTANT_R)
                ).value_in_unit(unit.kelvin),
                state.getPeriodicBoxVolume().value_in_unit(unit.nanometer**3)
                if sim.system.usesPeriodicBoundaryConditions()
                else None,
                rmsd,
            ]
            if not all(math.isfinite(v) for v in row if v is not None):
                raise ValueError("Nonfinite dynamics observable")
            if biases:
                bias_writer.writerow(
                    [sim.currentStep, *observe(sim.topology, state, biases)]
                )
            writer.writerow(row)
            progress("dynamics", done, job.steps)
    sim.saveCheckpoint(str(out / "restart.chk"))
    sim.saveState(str(out / "state.xml"))
    result.update(
        start_step=start,
        end_step=sim.currentStep,
        frames=samples,
        report_interval=interval,
        first_report_step=start + first,
        time_ps=ctx.getTime().value_in_unit(unit.picosecond),
    )
    if analyze:
        rmsf = np.sqrt(np.maximum(m2.sum(1) / samples, 0))
        with (out / "rmsf.csv").open("w", newline="") as log:
            csv.writer(log).writerows(
                [
                    ["residue", "ca_rmsf_nm"],
                    *[
                        (residue_id(a.residue), v)
                        for a, v in zip(ca, rmsf, strict=True)
                    ],
                ]
            )


def openmm_task(job, out, progress, parent):
    import openmm as mm
    from openmm import app, unit

    platform = mm.Platform.getPlatformByName(os.getenv("OPENMM_PLATFORM", "CPU"))
    if precision := os.getenv("OPENMM_PRECISION"):
        if (
            precision not in {"single", "mixed", "double"}
            or "Precision" not in platform.getPropertyNames()
        ):
            raise ValueError("OPENMM_PRECISION unsupported on the configured platform")
        platform.setPropertyDefaultValue("Precision", precision)
    if isinstance(job, Edit):
        return edit(job, platform, progress)
    progress("build")
    if isinstance(job, Resume):
        sim, result = restart(parent, platform)
    else:
        sim, result = prepare(job, platform, progress)
    ctx = sim.context
    result.update(
        platform=platform.getName(),
        openmm=mm.__version__,
        atoms=sim.system.getNumParticles(),
    )

    biases = (
        job.biases
        if not isinstance(job, Resume)
        else [Bias.model_validate(b) for b in result["protocol"].get("biases", [])]
    )
    biases = observation_indices(sim.topology, biases)
    if biases:
        result["initial_geometry"] = observe(
            sim.topology, ctx.getState(positions=True), biases
        )
    platform = ctx.getPlatform()
    result["platform"] = platform.getName()
    result["platform_properties"] = {
        name: platform.getPropertyValue(ctx, name)
        for name in platform.getPropertyNames()
        if name
        in ("DeviceIndex", "DeviceName", "Precision", "Threads", "DeterministicForces")
    }
    kj = unit.kilojoules_per_mole
    if not isinstance(job, Energy):
        result["initial_kj_mol"] = (
            ctx.getState(energy=True).getPotentialEnergy().value_in_unit(kj)
        )
        if isinstance(job, Minimize):
            progress("minimize")
            sim.minimizeEnergy(
                job.tolerance_kj_mol_nm * kj / unit.nanometer, job.max_iterations
            )
        else:
            if isinstance(job, Dynamics):
                if job.minimize_iterations:
                    progress("minimize")
                    sim.minimizeEnergy(maxIterations=job.minimize_iterations)
                    result["minimized_kj_mol"] = (
                        ctx.getState(energy=True).getPotentialEnergy().value_in_unit(kj)
                    )
                ctx.setVelocitiesToTemperature(
                    job.temperature_k * unit.kelvin, job.seed
                )
            dynamics(sim, job, out, progress, result, biases)
    elif job.components:
        result["components_kj_mol"] = {
            f"{i}.{force.getName()}": ctx.getState(energy=True, groups={i})
            .getPotentialEnergy()
            .value_in_unit(kj)
            for i, force in enumerate(sim.system.getForces())
        }
    forces = isinstance(job, Energy) and job.forces
    state = ctx.getState(energy=True, positions=True, forces=forces)
    result["potential_kj_mol"] = state.getPotentialEnergy().value_in_unit(kj)
    if biases:
        result["final_geometry"] = observe(sim.topology, state, biases)
    if forces:
        result["forces_kj_mol_nm"] = (
            state.getForces(asNumpy=True).value_in_unit(kj / unit.nanometer).tolist()
        )
    if sim.system.usesPeriodicBoundaryConditions():
        sim.topology.setPeriodicBoxVectors(state.getPeriodicBoxVectors())
        result["box_vectors_nm"] = (
            state.getPeriodicBoxVectors(asNumpy=True)
            .value_in_unit(unit.nanometer)
            .tolist()
        )
    output = io.StringIO()
    app.PDBFile.writeFile(sim.topology, state.getPositions(), output, keepIds=True)
    result["pdb"] = output.getvalue()
    return result
