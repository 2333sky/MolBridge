"""Validated wire format shared by HTTP, MCP and isolated workers."""

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)

Table = Literal[
    "residues",
    "pairs",
    "rmsf",
    "observables",
    "gradients",
    "changes",
    "biases",
    "measurements",
    "minimization",
]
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
    artifact: Literal["final.pdb", "original.pdb", "preview.pdb"] = "final.pdb"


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
                or not all(-1000 < float(line[i : i + 8]) < 10000 for i in (30, 38, 46))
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


AtomId = Annotated[
    str,
    Field(
        pattern=r"^[^:\s]?:-?\d{1,4}[A-Za-z]?:[^:\s]{1,4}$",
        description="Chain:number[icode]:atom, e.g. A:6:CA",
    ),
]
Vector = Annotated[
    list[Annotated[float, Field(ge=-999, le=9999)]], Field(min_length=3, max_length=3)
]
PointList = Annotated[
    list[AtomId],
    Field(
        min_length=2, max_length=4, description="2 distance, 3 angle, 4 signed torsion"
    ),
]


class Geometry(Structure):
    measurements: list[PointList] = Field(default_factory=list, max_length=64)
    center: AtomId | None = None
    radius_angstrom: float = Field(default=5, gt=0, le=20)
    limit: int = Field(default=40, ge=1, le=200)

    @model_validator(mode="after")
    def require_query(self):
        if not self.measurements and self.center is None:
            raise ValueError("Supply measurements or a neighborhood center")
        return self


class SetAtom(RequestModel):
    kind: Literal["position"]
    atom: AtomId
    xyz_angstrom: Vector


class Rotate(RequestModel):
    kind: Literal["torsion"]
    atoms: list[AtomId] = Field(min_length=4, max_length=4)
    degrees: float = Field(ge=-180, le=180)


class Translate(RequestModel):
    kind: Literal["translate"]
    chain: str = Field(max_length=1)
    delta_angstrom: Vector


class Edit(Structure):
    operation: Literal["openmm.edit"]
    keep_chains: list[Annotated[str, Field(max_length=1)]] | None = Field(
        default=None, min_length=1, max_length=62
    )
    delete_water: bool = False
    remove_residues: Residues | None = None
    repair_missing_heavy: bool = False
    seed: Seed = 42
    moves: list[
        Annotated[SetAtom | Rotate | Translate, Field(discriminator="kind")]
    ] = Field(default_factory=list, max_length=64)


class Bias(RequestModel):
    atoms: PointList
    target: float = Field(description="Å for distance or degrees for angle/torsion")
    k: float = Field(gt=0, le=1e6, description="kJ mol^-1 nm^-2 or kJ mol^-1 rad^-2")

    @model_validator(mode="after")
    def validate_target(self):
        n = len(self.atoms)
        if (
            len(set(self.atoms)) != n
            or not {
                2: 0 < self.target <= 200,
                3: 0 < self.target < 180,
                4: -180 <= self.target <= 180,
            }[n]
        ):
            raise ValueError("Invalid restraint atoms or target")
        return self


class Anchor(SetAtom):
    kind: Literal["position"] = "position"
    k_kj_mol_nm2: float = Field(gt=0, le=1e6)


class Replacement(RequestModel):
    residue: str = Field(min_length=2, max_length=12)
    expected: str = Field(pattern="^[A-Z]{3}$")
    identity: Literal[
        "ALA",
        "ARG",
        "ASN",
        "ASP",
        "CYS",
        "GLN",
        "GLU",
        "GLY",
        "HIS",
        "ILE",
        "LEU",
        "LYS",
        "MET",
        "PHE",
        "PRO",
        "SER",
        "THR",
        "TRP",
        "TYR",
        "VAL",
    ]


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


class AmberTopology(RequestModel):
    amber_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class OpenMM(Structure):
    forcefield: (
        Literal["ff14SB", "ff19SB", "amber14-all", "amber19-all"] | AmberTopology
    ) = "ff14SB"
    solvent: Literal["vacuum", "obc2", "gbn2", "tip3p"] = "vacuum"
    water: Water | None = None
    add_hydrogens: bool = False
    protonation: dict[
        Annotated[str, Field(max_length=12)],
        Literal["HID", "HIE", "HIP", "ASH", "ASP", "GLH", "GLU", "LYN", "LYS"],
    ] = Field(default_factory=dict, max_length=256)
    biases: list[Bias] = Field(default_factory=list, max_length=64)
    anchors: list[Anchor] = Field(default_factory=list, max_length=256)
    ph: float = Field(
        default=7, ge=0, le=14, description="Used only when adding hydrogens"
    )
    seed: Seed = 42

    @model_validator(mode="after")
    def solvent_options(self):
        if isinstance(self.forcefield, AmberTopology) and (
            self.add_hydrogens or self.solvent == "tip3p"
        ):
            raise ValueError(
                "An Amber topology fixes atom count. Do not add hydrogen or solvent"
            )
        if self.protonation and not self.add_hydrogens:
            raise ValueError("protonation requires add_hydrogens")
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
    trace_minimization: bool = False
    operation: Literal["openmm.minimize"]
    movable_residues: Residues | None = None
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
    measurements: list[PointList] = Field(
        default_factory=list,
        max_length=64,
        description="Passive MD distances (Å), angles and signed torsions (degrees). Adds no forces.",
    )

    @field_validator("measurements")
    @classmethod
    def check_measurements(cls, groups):
        if any(len(set(row)) != len(row) for row in groups):
            raise ValueError("Measurements need distinct atoms within each group")
        return groups

    operation: Literal["openmm.md"]
    temperature_k: float = Field(default=300, ge=1, le=500)
    timestep_fs: float = Field(default=1, gt=0, le=2)
    friction_per_ps: float = Field(default=1, gt=0, le=100)
    pressure_bar: float | None = Field(default=None, ge=0.1, le=100)
    minimize_iterations: int = Field(default=0, ge=0, le=5000)
    ca_restraint: Restraint | None = None

    @model_validator(mode="after")
    def pressure_options(self):
        if self.pressure_bar is not None and (
            not self.water or self.ca_restraint or self.anchors
        ):
            raise ValueError("NPT requires tip3p without fixed position restraints")
        if self.water and not self.minimize_iterations:
            raise ValueError("Minimize newly solvated systems before dynamics")
        return self


class Frame(RequestModel):
    """Extract a solute snapshot from a completed MD segment. Frames start at zero."""

    operation: Literal["openmm.frame"]
    parent_job_id: JobId
    frame_index: int = Field(ge=0, lt=5000)


class Resume(Segment):
    operation: Literal["openmm.resume"]
    parent_job_id: JobId


class CifReference(RequestModel):
    job_id: JobId
    artifact: Literal["final.cif", "original.cif"]


class ModelingInput(RequestModel):
    # Keep the historical field for backwards-compatible clients.
    pdb: Annotated[str, Field(max_length=5242880)] | Reference | CifReference
    format: Literal["pdb", "cif"] = "pdb"

    @model_validator(mode="after")
    def validate_source(self):
        if isinstance(self.pdb, str):
            if self.format == "cif":
                from .cif import read_cif

                if not self.pdb.isascii() or "\0" in self.pdb:
                    raise ValueError("Expected ASCII mmCIF")
                read_cif(self.pdb)
            else:
                if len(self.pdb) > 1000000:
                    raise ValueError("PDB exceeds 1 MB")
                check_pdb(self.pdb)
        elif isinstance(self.pdb, CifReference) != (self.format == "cif"):
            raise ValueError("Source artifact format mismatch")
        return self


class TMol(ModelingInput):
    output_format: Literal["cif"] | None = None
    seed: Seed = 42
    optimize_hydrogens: bool = True


class Pack(TMol):
    operation: Literal["tmol.edit"]
    replacements: list[Replacement] = Field(default_factory=list, max_length=32)
    repack: Residues | None = None
    repack_all: bool = False
    shell_angstrom: float = Field(default=0, ge=0, le=12)
    chi_iterations: int = Field(default=0, ge=0, le=200)

    @model_validator(mode="after")
    def check_edit(self):
        targets = [r.residue for r in self.replacements]
        if self.repack_all:
            if targets or self.repack or self.shell_angstrom:
                raise ValueError("Global repack excludes local targets and shell")
            return self
        if not (targets or self.repack) or len(set(targets)) != len(targets):
            raise ValueError("Provide unique replacements or residues to repack")
        return self


class Interaction(RequestModel):
    left: Residues
    right: Residues

    @model_validator(mode="after")
    def disjoint(self):
        a, b = set(self.left), set(self.right)
        if len(a) != len(self.left) or len(b) != len(self.right) or a & b:
            raise ValueError("Interaction selections must be unique and disjoint")
        if len(a) * len(b) > 8192:
            raise ValueError("Choose at most 8192 cross-group pairs")
        return self


class Score(TMol):
    interaction: Interaction | None = None
    operation: Literal["tmol.score"]
    per_residue: bool = False
    gradients: bool = False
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
    space: Literal["cartesian", "chi"] = "cartesian"
    max_iterations: int = Field(default=50, ge=1, le=500)
    movable_residues: Residues | None = None


class Relax(TMol):
    operation: Literal["tmol.relax"]
    repeats: int = Field(default=1, ge=1, le=3)
    iterations_per_stage: int = Field(default=30, ge=1, le=200)


Task = Annotated[
    Energy
    | Minimize
    | Dynamics
    | Frame
    | Resume
    | Score
    | Batch
    | Cartesian
    | Relax
    | Edit
    | Pack,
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
