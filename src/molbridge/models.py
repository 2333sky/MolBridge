"""Validated wire format shared by HTTP, MCP and isolated workers."""

from math import isfinite
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)

Table = Literal["residues", "pairs", "rmsf", "observables"]
JobId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Seed = Annotated[int, Field(ge=1, le=2147483647)]
Steps = Annotated[int, Field(ge=1, le=10_000_000)]
Interval = Annotated[int, Field(ge=1, le=10_000_000)]
Residues = Annotated[
    list[Annotated[str, Field(min_length=2, max_length=12)]],
    Field(
        min_length=1,
        max_length=1000,
        description="PDB chain:number[icode], e.g. A:42, B:13A, :1 for blank chain",
    ),
]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Reference(RequestModel):
    job_id: JobId


def check_pdb(value):
    if not value.isascii() or "\0" in value:
        raise ValueError("Expected ASCII PDB")
    atoms = set()
    for line in value.splitlines():
        record = line[:6].strip()
        if record in ("MODEL", "ENDMDL"):
            raise ValueError("Extract one model without MODEL records")
        if record in ("ATOM", "HETATM"):
            if (
                len(line) < 54
                or line[16] != " "
                or not all(isfinite(float(line[i : i + 8])) for i in (30, 38, 46))
            ):
                raise ValueError(
                    "Resolve alternate locations and check XYZ coordinates"
                )
            key = (line[21:27], line[12:16].strip())
            if key in atoms:
                raise ValueError(
                    "Duplicate atom identity. Assign unique chain and residue IDs"
                )
            atoms.add(key)
    if not 1 <= len(atoms) <= 10000:
        raise ValueError("Expected 1–10000 atoms")
    return value


PDB = Annotated[
    str,
    Field(min_length=54, max_length=1_000_000, description="Single-model PDB text, Å"),
]


class Structure(RequestModel):
    pdb: PDB | Reference

    @field_validator("pdb")
    @classmethod
    def validate_pdb(cls, value):
        return check_pdb(value) if isinstance(value, str) else value


class Water(RequestModel):
    padding_nm: float = Field(default=1.0, ge=0.8, le=2.5)
    cutoff_nm: float = Field(default=0.9, ge=0.7, le=1.4)
    salt_molar: float = Field(default=0.0, ge=0, le=1)

    @model_validator(mode="after")
    def check_box(self):
        if self.padding_nm < self.cutoff_nm:
            raise ValueError("TIP3P padding must cover the PME cutoff")
        return self


class Restraint(RequestModel):
    residues: Residues | None = None
    k_kj_mol_nm2: float = Field(gt=0, le=10000)


class OpenMM(Structure):
    forcefield: Literal["ff14SB", "ff19SB"] = "ff14SB"
    solvent: Literal["vacuum", "obc2", "gbn2", "tip3p"] = "vacuum"
    water: Water | None = None
    add_hydrogens: bool = False
    ph: float = Field(
        default=7, ge=0, le=14, description="Used only when adding hydrogens"
    )
    seed: Seed = 42

    @model_validator(mode="after")
    def solvent_options(self):
        if self.solvent == "tip3p":
            self.water = self.water or Water()
        elif self.water is not None:
            raise ValueError("water requires tip3p")
        return self


class Energy(OpenMM):
    operation: Literal["openmm.energy"]
    forces: bool = False
    components: bool = False


class Minimize(OpenMM):
    operation: Literal["openmm.minimize"]
    max_iterations: int = Field(default=200, ge=1, le=5000)
    tolerance_kj_mol_nm: float = Field(default=10, gt=0, le=1000)
    ca_restraint: Restraint | None = None


class Segment(RequestModel):
    steps: Steps
    report_interval: Interval | None = None

    @model_validator(mode="after")
    def bounded_frames(self):
        if self.report_interval and (
            self.steps % self.report_interval
            or self.steps // self.report_interval > 5000
        ):
            raise ValueError("report_interval must divide steps and give 1–5000 frames")
        return self


class Dynamics(OpenMM, Segment):
    operation: Literal["openmm.md"]
    temperature_k: float = Field(default=300, ge=1, le=500)
    timestep_fs: float = Field(default=1, gt=0, le=2)
    friction_per_ps: float = Field(default=1, gt=0, le=100)
    pressure_bar: float | None = Field(default=None, ge=0.1, le=100)
    minimize_iterations: int = Field(default=0, ge=0, le=5000)
    ca_restraint: Restraint | None = None

    @model_validator(mode="after")
    def pressure_options(self):
        if self.pressure_bar is not None and (not self.water or self.ca_restraint):
            raise ValueError("NPT requires tip3p without fixed position restraints")
        if self.water and not self.minimize_iterations:
            raise ValueError("Minimize newly solvated systems before dynamics")
        return self


class Resume(Segment):
    operation: Literal["openmm.resume"]
    parent_job_id: JobId


class TMol(Structure):
    seed: Seed = 42
    optimize_hydrogens: bool = True


class Score(TMol):
    operation: Literal["tmol.score"]
    per_residue: bool = False
    top_pairs: int = Field(default=0, ge=0, le=500)


class Batch(RequestModel):
    operation: Literal["tmol.batch_score"]
    pdb: list[PDB] = Field(min_length=1, max_length=16)
    seed: Seed = 42
    optimize_hydrogens: bool = True

    @field_validator("pdb")
    @classmethod
    def validate_batch(cls, values):
        if sum(map(len, values)) > 1_000_000:
            raise ValueError("Batch exceeds 1 MB")
        return [check_pdb(value) for value in values]


class Cartesian(TMol):
    operation: Literal["tmol.minimize"]
    max_iterations: int = Field(default=50, ge=1, le=500)
    movable_residues: Residues | None = None


class Relax(TMol):
    operation: Literal["tmol.relax"]
    repeats: int = Field(default=1, ge=1, le=3)
    iterations_per_stage: int = Field(default=30, ge=1, le=200)


Task = Annotated[
    Energy | Minimize | Dynamics | Resume | Score | Batch | Cartesian | Relax,
    Field(discriminator="operation"),
]
schema = TypeAdapter(Task)


def select(labels, requested):
    if len(set(labels)) != len(labels):
        raise ValueError("Ambiguous chain, residue number and insertion code")
    if requested is None:
        return list(range(len(labels)))
    indices = {label: i for i, label in enumerate(labels)}
    if len(set(requested)) != len(requested) or not set(requested) <= indices.keys():
        raise ValueError(
            "Duplicate or unknown residue selection. Check chain:number[icode]"
        )
    return [indices[label] for label in requested]
