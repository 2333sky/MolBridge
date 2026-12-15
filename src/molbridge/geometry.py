"""PDB-space geometry in Å, with signed dihedrals in the OpenMM convention."""

import csv
import math
from collections import Counter


def atoms(text, fmt="pdb"):
    if fmt == "cif":
        from .cif import read_cif

        return {
            f"{label}:{atom}": (r["name"], xyz)
            for label, r in read_cif(text)[0].items()
            for atom, xyz in r["atoms"].items()
        }
    result = {}
    for line in text.splitlines():
        if line[:6].strip() not in ("ATOM", "HETATM"):
            continue
        key = f"{line[21].strip()}:{line[22:26].strip()}{line[26].strip()}:{line[12:16].strip()}"
        if key in result:
            raise ValueError(f"Ambiguous atom {key}")
        result[key] = (
            line[17:20].strip(),
            tuple(float(line[i : i + 8]) for i in (30, 38, 46)),
        )
    return result


def diff(a, b):
    return tuple(x - y for x, y in zip(a, b, strict=True))


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def measure(points):
    if len(points) == 2:
        return math.dist(*points)
    a, b, c = points[:3]
    u, v = diff(a, b), diff(c, b)
    if min(math.hypot(*u), math.hypot(*v)) < 1e-9:
        raise ValueError("Undefined angle at coincident atoms")
    n = cross(v, u)
    if len(points) == 3:
        return math.degrees(math.atan2(math.hypot(*n), math.sumprod(u, v)))
    m = cross(v, diff(points[3], c))
    if min(math.hypot(*n), math.hypot(*m)) < 1e-9:
        raise ValueError("Undefined dihedral at collinear atoms")
    return math.degrees(
        math.atan2(math.sumprod(cross(n, m), v) / math.hypot(*v), math.sumprod(n, m))
    )


def geometry(query):
    index = atoms(query.pdb)

    def xyz(key):
        if key not in index:
            raise ValueError(f"Unknown atom {key}")
        return index[key][1]

    values = []
    for ids in query.measurements:
        values.append(
            {
                "atoms": ids,
                "value": measure([xyz(key) for key in ids]),
                "unit": "angstrom" if len(ids) == 2 else "degree",
            }
        )
    result = {"measurements": values}
    if query.center:
        point = xyz(query.center)
        near = sorted(
            (math.dist(point, pos), key)
            for key, (_, pos) in index.items()
            if key != query.center
        )
        near = [(d, k) for d, k in near if d <= query.radius_angstrom]
        result.update(
            center_angstrom=point,
            total_neighbors=len(near),
            neighbors=[
                {
                    "atom": key,
                    "resname": index[key][0],
                    "distance_angstrom": d,
                    "xyz_angstrom": xyz(key),
                }
                for d, key in near[: query.limit]
            ],
        )
    return result


def write_changes(before, after, out, fmt="pdb", output=None):
    """Compare serialized structures directly, without alignment or serial-number assumptions."""
    original, current = atoms(before, fmt), atoms(after, output or fmt)
    counts = Counter()
    largest = 0.0
    with (out / "changes.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "atom",
                "change",
                "from_name",
                "to_name",
                "dx_A",
                "dy_A",
                "dz_A",
                "x_A",
                "y_A",
                "z_A",
            ]
        )
        for key in sorted(original.keys() | current.keys()):
            old, a = original.get(key, (None, None))
            new, b = current.get(key, (None, None))
            if a == b and old == new:
                continue
            kind = (
                "added"
                if a is None
                else "removed"
                if b is None
                else "renamed"
                if old != new
                else "moved"
            )
            delta = (None,) * 3
            if a and b:
                delta = tuple(round(v, 3) for v in diff(b, a))
                largest = max(largest, math.hypot(*delta))
            writer.writerow([key, kind, old, new, *delta, *(b or (None,) * 3)])
            counts[kind] += 1
    return {"counts": dict(counts), "max_shared_displacement_angstrom": largest}
