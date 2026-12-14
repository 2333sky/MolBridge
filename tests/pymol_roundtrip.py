"""Optional live check. Run from repository root against a running service."""

import math
import sys
from pathlib import Path

import pymol2

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from pymol_editor import PyMOLEditor


def main():
    with pymol2.PyMOL() as p:
        cmd = p.cmd
        cmd.load("tests/data/1UBQ.pdb", "ubq")
        bridge = PyMOLEditor(cmd)
        bridge.install()

        def angle(name):
            return cmd.get_dihedral(
                *(
                    f"{name} and chain A and resi 6 and name {atom}"
                    for atom in ("N", "CA", "CB", "CG")
                )
            )

        def finish():
            bridge.pending.result(timeout=150)
            return bridge.poll()

        original = angle(bridge.start("ubq"))
        bridge.turn("A:6:N A:6:CA A:6:CB A:6:CG", 60)
        edited = angle(finish())
        assert math.isclose(edited, 60, abs_tol=0.1)
        assert math.isclose(angle(bridge.undo()), original, abs_tol=0.001)
        assert math.isclose(angle(bridge.redo()), edited, abs_tol=0.001)
        bridge.replace("A:6", "LYS", "SER", 3)
        replaced = finish()
        assert cmd.count_atoms(f"{replaced} and resi 6 and resn SER and name OG") == 1
        cmd.alter_state(1, f"{replaced} and resi 6 and name OG", "x=x+0.1")
        bridge.fit("A:6:OG", "A:5 A:6 A:7")
        refined = finish()
        assert cmd.count_atoms(refined) == 1220
        assert cmd.count_atoms("ubq") == 602
        print("Angles", original, edited, "refined atoms", cmd.count_atoms(refined))
        bridge.pool.shutdown()


if __name__ == "__main__":
    main()
