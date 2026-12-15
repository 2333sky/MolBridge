"""Cheap PDB diagnostics shared by clients and workers. No chemical edits."""

from collections import Counter
from math import dist

AMINO = set(
    "ALA ARG ASN ASP CYS GLN GLU GLY HIS ILE LEU LYS MET PHE PRO SER THR TRP TYR VAL HID HIE HIP CYX".split()
)


def inspect_pdb(text):
    residues = {}
    segment = 0
    for line in text.splitlines():
        record = line[:6].strip()
        if record == "TER":
            segment += 1
        if record not in ("ATOM", "HETATM"):
            continue
        chain = line[21].strip()
        label = f"{chain}:{line[22:27].strip()}"
        name = line[17:20].strip()
        entry = residues.setdefault(
            label, {"chain": chain, "name": name, "segment": segment, "atoms": {}}
        )
        if name != entry["name"] or entry["segment"] != segment:
            raise ValueError("Ambiguous residue identity")
        entry["atoms"][line[12:16].strip()] = tuple(
            float(line[i : i + 8]) for i in (30, 38, 46)
        )
    return inspect_records(residues)


def inspect_records(residues):
    previous = None
    gaps = []
    missing = {}
    other = Counter()
    for label, entry in residues.items():
        if entry["name"] not in AMINO:
            other[entry["name"]] += 1
            continue
        atoms = entry["atoms"]
        absent = sorted({"CA", "C", "N", "O"} - atoms.keys())
        if absent:
            missing[label] = absent
        if previous:
            prev_id, prev = previous
            if (
                (entry["chain"], entry["segment"]) == (prev["chain"], prev["segment"])
                and "C" in prev["atoms"]
                and "N" in atoms
            ):
                length = dist(prev["atoms"]["C"], atoms["N"])
                if not 1.0 <= length <= 1.8:
                    gaps.append(
                        {"from": prev_id, "to": label, "c_n_angstrom": round(length, 3)}
                    )
        previous = (label, entry)
    return {
        "atoms": sum(len(r["atoms"]) for r in residues.values()),
        "residues": len(residues),
        "chains": dict(Counter(r["chain"] for r in residues.values())),
        "other_residues": dict(other),
        "missing_backbone": missing,
        "suspect_peptide_bonds": gaps,
    }
