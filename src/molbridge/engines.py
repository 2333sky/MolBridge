"""Only the selected worker imports native libraries."""

import io
import os
import random

from .models import Batch, Cartesian, Dynamics, Energy, Minimize


def openmm_task(job):
    import openmm as mm
    from openmm import app, unit

    random.seed(job.seed)
    platform = mm.Platform.getPlatformByName(os.getenv("OPENMM_PLATFORM", "CPU"))
    pdb = app.PDBFile(io.StringIO(job.pdb))
    model = app.Modeller(pdb.topology, pdb.positions)
    files = [
        {
            "ff14SB": "amber14/protein.ff14SB.xml",
            "ff19SB": "amber19/protein.ff19SB.xml",
        }[job.forcefield]
    ]
    if job.solvent == "obc2":
        files.append("implicit/obc2.xml")
    ff = app.ForceField(*files)
    if job.add_hydrogens:
        model.addHydrogens(ff, pH=job.ph, platform=platform)
    md = isinstance(job, Dynamics)
    system = ff.createSystem(
        model.topology,
        nonbondedMethod=app.NoCutoff,
        constraints=app.HBonds if md else None,
    )
    if md:
        integrator = mm.LangevinMiddleIntegrator(
            job.temperature_k * unit.kelvin,
            job.friction_per_ps / unit.picosecond,
            job.timestep_fs * unit.femtosecond,
        )
        integrator.setRandomNumberSeed(job.seed)
    else:
        integrator = mm.VerletIntegrator(1 * unit.femtosecond)
    sim = app.Simulation(model.topology, system, integrator, platform)
    ctx = sim.context
    ctx.setPositions(model.positions)
    result = {
        "platform": platform.getName(),
        "atoms": system.getNumParticles(),
        "parameters": files,
    }
    kj = unit.kilojoules_per_mole
    if isinstance(job, Minimize) or md:
        result["initial_kj_mol"] = (
            ctx.getState(getEnergy=True).getPotentialEnergy().value_in_unit(kj)
        )
        if md:
            ctx.setVelocitiesToTemperature(job.temperature_k * unit.kelvin, job.seed)
            sim.step(job.steps)
            result["time_ps"] = ctx.getTime().value_in_unit(unit.picosecond)
        else:
            sim.minimizeEnergy(
                job.tolerance_kj_mol_nm * kj / unit.nanometer, job.max_iterations
            )
    forces = isinstance(job, Energy) and job.forces
    state = ctx.getState(getEnergy=True, getPositions=True, getForces=forces)
    result["potential_kj_mol"] = state.getPotentialEnergy().value_in_unit(kj)
    if forces:
        result["forces_kj_mol_nm"] = (
            state.getForces(asNumpy=True).value_in_unit(kj / unit.nanometer).tolist()
        )
    output = io.StringIO()
    app.PDBFile.writeFile(model.topology, state.getPositions(), output, keepIds=True)
    result["pdb"] = output.getvalue()
    return result


def tmol_task(job):
    import tmol
    import torch

    device = torch.device(os.getenv("TMOL_DEVICE", "cpu"))

    def load(text):
        return tmol.pose_stack_from_file(io.StringIO(text), "pdb", device=device)

    if isinstance(job, Batch):
        pose = tmol.PoseStackBuilder.from_poses([load(text) for text in job.pdb])
    else:
        pose = load(job.pdb)
    sfxn = tmol.beta2016_score_function(device=device)
    score = sfxn.render_whole_pose_scoring_module(pose)
    result = {
        "function": "beta2016",
        "device": str(device),
        "torch": str(torch.__version__),
    }
    if isinstance(job, Batch):
        terms = score(pose.coords, sum_terms=False)
        result["scores"] = terms.sum(dim=0).tolist()
        result["weighted_terms"] = {
            key.name: values
            for key, values in zip(sfxn.all_score_types(), terms.tolist(), strict=True)
        }
        return result
    if isinstance(job, Cartesian):
        result["initial_score"] = score(pose.coords).item()
        pose = tmol.run_cart_min(
            pose, sfxn, optimizer_kwargs={"max_iter": job.max_iterations}
        )
    result["score"] = score(pose.coords).item()
    if not torch.isfinite(pose.coords).all():
        raise ValueError("Invalid coordinates")
    result["pdb"] = tmol.file_from_pose_stack(pose, file_format="pdb")
    return result


ENGINES = {"openmm": openmm_task, "tmol": tmol_task}
