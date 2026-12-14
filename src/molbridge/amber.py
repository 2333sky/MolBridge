"""Administrator-provisioned, content-addressed Amber topologies."""

import hashlib
import os
from pathlib import Path


def load_topology(digest, topology):
    from openmm import app

    directory = os.getenv("MOLBRIDGE_AMBER_DIR")
    if not directory:
        raise ValueError("Amber topology storage is disabled")
    path = Path(directory) / (digest + ".prmtop")
    if path.is_symlink() or not path.is_file():
        raise ValueError("Unknown Amber topology")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Amber topology checksum mismatch")
    params = app.AmberPrmtopFile(str(path))
    expected = params.topology
    if expected.getPeriodicBoxVectors() is not None:
        raise ValueError("Only nonperiodic Amber topologies are supported")

    def identities(top):
        return [
            (a.residue.index, a.residue.name, a.name, a.element) for a in top.atoms()
        ]

    def bonds(top):
        return {tuple(sorted((a.index, b.index))) for a, b in top.bonds()}

    if identities(topology) != identities(expected) or bonds(topology) != bonds(
        expected
    ):
        raise ValueError(
            "Amber topology mismatch. Check atom order, names, elements, residue boundaries and CONECT records"
        )
    return params
