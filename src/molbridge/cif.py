"""Read one asymmetric unit without converting through fixed-width PDB."""

import math
import re

import gemmi


def read_cif(text):
    try:
        block = gemmi.cif.read_string(text).sole_block()
        fields = block.get_mmcif_category("_atom_site.")
    except (RuntimeError, ValueError) as exc:
        raise ValueError("Expected one valid mmCIF data block") from exc
    n = len(fields.get("Cartn_x", []))
    if not 1 <= n <= 10000:
        raise ValueError("Expected 1–10000 atoms")
    residues = {}
    identities = {}
    mapping = []
    models = set()
    for i in range(n):

        def get(key, fallback=""):
            value = fields[key][i] if key in fields else None
            return value or fallback

        model = get("pdbx_PDB_model_num", "1")
        models.add(model)
        chain = get("auth_asym_id", get("label_asym_id"))
        seq = get("auth_seq_id", get("label_seq_id"))
        ins = get("pdbx_PDB_ins_code")
        name = get("auth_comp_id", get("label_comp_id"))
        atom = get("auth_atom_id", get("label_atom_id"))
        label = f"{chain}:{seq}{ins}"
        if (
            len(models) != 1
            or get("label_alt_id")
            or get("auth_alt_id")
            or not re.fullmatch(r"[^:\s]*:-?\d+[A-Za-z]?", label)
            or str(int(seq)) != seq
            or len(label) > 12
            or not name
            or not atom
            or ":" in atom
            or any(c.isspace() for c in atom)
        ):
            raise ValueError("Unsupported model, alternate location or atom identity")
        identity = (
            model,
            get("label_asym_id"),
            chain,
            seq,
            get("label_seq_id"),
            ins,
            name,
        )
        if identities.setdefault(label, identity) != identity:
            raise ValueError("Ambiguous author residue identifier")
        entry = residues.setdefault(
            label, {"chain": chain, "segment": 0, "name": name, "atoms": {}}
        )
        xyz = tuple(float(get("Cartn_" + axis)) for axis in "xyz")
        if atom in entry["atoms"] or not all(map(math.isfinite, xyz)):
            raise ValueError("Duplicate atom or invalid coordinates")
        entry["atoms"][atom] = xyz
        mapping.append(
            {"residue": label, "atom": atom, "label_atom_id": get("label_atom_id")}
        )
    keys = (
        "model",
        "label_asym_id",
        "auth_asym_id",
        "auth_seq_id",
        "label_seq_id",
        "insertion_code",
        "comp_id",
    )
    return residues, {
        "residues": [
            dict(zip(keys, v, strict=True), id=k) for k, v in identities.items()
        ],
        "atoms": mapping,
    }
