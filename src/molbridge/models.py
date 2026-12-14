"""The same task schema is used by HTTP, MCP and the worker."""

from math import isfinite
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Structure(RequestModel):
    pdb: str = Field(
        min_length=54,
        max_length=1_000_000,
        description="Inline single-model PDB, Cartesian coordinates in Å.",
    )

    @field_validator("pdb")
    @classmethod
    def validate_pdb(cls, value: str) -> str:
        if not value.isascii() or "\0" in value:
            raise ValueError("Expected ASCII PDB")
        atoms = 0
        for line in value.splitlines():
            record = line[:6].strip()
            if record in ("MODEL", "ENDMDL"):
                raise ValueError("Extract one model without MODEL records")
            if record in ("ATOM", "HETATM"):
                atoms += 1
                if (
                    len(line) < 54
                    or line[16] != " "
                    or not all(isfinite(float(line[i : i + 8])) for i in (30, 38, 46))
                ):
                    raise ValueError(
                        "Resolve alternate locations and check XYZ coordinates"
                    )
        if not 1 <= atoms <= 10000:
            raise ValueError("Expected 1–10000 atoms")
        return value


class OpenMM(Structure):
    forcefield: Literal["ff14SB", "ff19SB"] = "ff14SB"
    solvent: Literal["vacuum", "obc2"] = "vacuum"
    add_hydrogens: bool = False
    ph: float = Field(
        default=7, ge=0, le=14, description="Used only when adding hydrogen atoms"
    )
    seed: int = Field(default=42, ge=1, le=2147483647)


class Energy(OpenMM):
    operation: Literal["openmm.energy"]
    forces: bool = False


class Minimize(OpenMM):
    operation: Literal["openmm.minimize"]
    max_iterations: int = Field(default=200, ge=1, le=5000)
    tolerance_kj_mol_nm: float = Field(default=10, gt=0, le=1000)


class Dynamics(OpenMM):
    operation: Literal["openmm.md"]
    steps: int = Field(ge=1, le=100000)
    temperature_k: float = Field(default=300, ge=1, le=500)
    timestep_fs: float = Field(default=1, gt=0, le=2)
    friction_per_ps: float = Field(default=1, gt=0, le=100)


class Score(Structure):
    operation: Literal["tmol.score"]


class Batch(RequestModel):
    operation: Literal["tmol.batch_score"]
    pdb: list[str] = Field(
        min_length=1, max_length=16, description="Ordered PDB texts, 1 MB total"
    )

    @field_validator("pdb")
    @classmethod
    def validate_batch(cls, values):
        if sum(map(len, values)) > 1_000_000:
            raise ValueError("Batch exceeds 1 MB")
        for value in values:
            Structure(pdb=value)
        return values


class Cartesian(Structure):
    operation: Literal["tmol.minimize"]
    max_iterations: int = Field(default=50, ge=1, le=500)


Task = Annotated[
    Energy | Minimize | Dynamics | Score | Batch | Cartesian,
    Field(discriminator="operation"),
]
schema = TypeAdapter(Task)
