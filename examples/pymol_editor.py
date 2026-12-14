"""Run from the PyMOL command line with 'run examples/pymol_editor.py'.

All PyMOL commands operate on the caller's thread. A single background worker
does the network I/O. Poll explicitly to load a completed edit as a new object.
"""

import hashlib
from concurrent.futures import ThreadPoolExecutor

from molbridge.client import Client


class PyMOLEditor:
    def __init__(self, cmd):
        self.cmd = cmd
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.history = []
        self.index = 0

    def idle(self):
        if self.pending is not None:
            raise RuntimeError("Call mb_poll before editing the next revision")

    def start(self, selection="polymer.protein", state=1):
        self.idle()
        text = self.cmd.get_pdbstr(selection, state=int(state))
        if not text.strip():
            raise ValueError("Empty selection")
        self.history = [(text, text)]
        self.index = 0
        return self.show()

    def show(self):
        # Preserve source objects and previous snapshots. Hide only our last preview.
        if hasattr(self, "preview") and self.preview in self.cmd.get_names("objects"):
            self.cmd.disable(self.preview)
        name = self.cmd.get_unused_name("mb_revision")
        self.cmd.read_pdbstr(self.history[self.index][1], name, zoom=0)
        self.preview = name
        print("MolBridge", name, "revision", self.index)
        return name

    @staticmethod
    def compute(task):
        with Client() as client:
            job = client.submit(task)
            print("MolBridge job", job["id"])
            result = client.wait(job["id"])
            payload = (
                client.http.get(f"jobs/{job['id']}/artifacts/final.pdb")
                .raise_for_status()
                .content
            )
            if (
                hashlib.sha256(payload).hexdigest()
                != result["artifacts"]["final.pdb"]["sha256"]
            ):
                raise ValueError("PDB checksum mismatch")
            return {"job_id": job["id"]}, payload.decode("ascii")

    def submit(self, operation, **options):
        self.idle()
        if not self.history:
            raise RuntimeError("Call mb_start first")
        self.pending = self.pool.submit(
            self.compute,
            dict(operation=operation, pdb=self.history[self.index][0], **options),
        )

    def poll(self):
        if not self.pending or not self.pending.done():
            print("Waiting for MolBridge" if self.pending else "No pending edit")
            return None
        pending, self.pending = self.pending, None
        revision = pending.result()
        self.history[self.index + 1 :] = [revision]
        self.index += 1
        return self.show()

    def undo(self):
        self.idle()
        if not self.index:
            raise IndexError("No earlier revision")
        self.index -= 1
        return self.show()

    def redo(self):
        self.idle()
        if self.index + 1 >= len(self.history):
            raise IndexError("No later revision")
        self.index += 1
        return self.show()

    def turn(self, atoms, degrees):
        self.submit(
            "openmm.edit",
            moves=[dict(kind="torsion", atoms=atoms.split(), degrees=float(degrees))],
        )

    def replace(self, residue, expected, identity, shell=0):
        self.submit(
            "tmol.edit",
            replacements=[dict(residue=residue, expected=expected, identity=identity)],
            shell_angstrom=float(shell),
        )

    def repack(self, residues):
        self.submit("tmol.edit", repack=residues.split(), chi_iterations=10)

    def minimize(self, residues):
        self.submit(
            "openmm.minimize", add_hydrogens=True, movable_residues=residues.split()
        )

    def fit(self, atom, residues, k=3000):
        # The user may drag one atom in the displayed PyMOL object first.
        chain, resid, name = atom.split(":")
        model = self.cmd.get_model(self.preview, state=1)
        matches = [
            a.coord
            for a in model.atom
            if (a.chain, a.resi, a.name) == (chain, resid, name)
        ]
        if len(matches) != 1 or f"{chain}:{resid}" not in residues.split():
            raise ValueError("Select one unique atom within the movable residues")
        self.submit(
            "openmm.minimize",
            add_hydrogens=True,
            movable_residues=residues.split(),
            anchors=[
                dict(atom=atom, xyz_angstrom=list(matches[0]), k_kj_mol_nm2=float(k))
            ],
        )

    def install(self):
        for name in (
            "start",
            "turn",
            "replace",
            "repack",
            "minimize",
            "fit",
            "poll",
            "undo",
            "redo",
        ):
            self.cmd.extend("mb_" + name, getattr(self, name))


if __name__ in ("__main__", "pymol", "pymol.parsing") or "cmd" in globals():
    from pymol import cmd

    bridge = PyMOLEditor(cmd)
    bridge.install()
