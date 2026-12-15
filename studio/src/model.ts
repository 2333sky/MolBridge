import { Vec3 } from "molstar/lib/mol-math/linear-algebra/3d/vec3";
import { MinimizeRmsd } from "molstar/lib/mol-math/linear-algebra/3d/minimize-rmsd";

export const amino = Object.fromEntries(
  "ALA ARG ASN ASP CYS GLN GLU GLY HIS ILE LEU LYS MET PHE PRO SER THR TRP TYR VAL"
    .split(" ")
    .map((name, i) => [name, "ARNDCQEGHILKMFPSTWYV"[i]]),
);
export type Atom = {
  id: string;
  res: string;
  name: string;
  xyz: Vec3;
  heavy: boolean;
};
export type Residue = {
  id: string;
  chain: string;
  num: string;
  name: string;
  atoms: Atom[];
};
export type Model = ReturnType<typeof parse>;
export function parse(pdb: string) {
  if (pdb.length > 1000000 || /[^\x01-\x7f]/.test(pdb))
    throw Error("需要 1 MB 以内的 ASCII PDB 文件");
  const residues = new Map<string, Residue>(),
    atoms = new Map<string, Atom>();
  let segment = 0;
  const segments = new Map<string, number>();
  for (const line of pdb.split(/\r?\n/)) {
    const rec = line.slice(0, 6).trim();
    if (rec === "MODEL" || rec === "ENDMDL")
      throw Error("请先提取单个模型，移除 MODEL / ENDMDL");
    if (rec === "TER") segment++;
    if (rec !== "ATOM" && rec !== "HETATM") continue;
    const chain = line[21]?.trim(),
      num = line.slice(22, 27).trim(),
      res = chain + ":" + num;
    const name = line.slice(12, 16).trim(),
      id = res + ":" + name,
      code = line.slice(17, 20).trim();
    const coords = [30, 38, 46].map((i) => line.slice(i, i + 8).trim());
    if (
      line[16] !== " " ||
      !/^([^:\s]?):(-?\d{1,4}[A-Za-z]?):([^:\s]{1,4})$/.test(id) ||
      !code ||
      line.length < 54 ||
      coords.some((v) => !v || !(+v > -1000 && +v < 10000))
    )
      throw Error("请检查原子编号、坐标和交替构象（altLoc） · " + id);
    if (!residues.has(res)) {
      residues.set(res, { id: res, chain, num, name: code, atoms: [] });
      segments.set(res, segment);
    }
    const residue = residues.get(res)!;
    if (residue.name !== code || segments.get(res) !== segment || atoms.has(id))
      throw Error("原子或残基标识不唯一 · " + id);
    const elem = line.slice(76, 78).trim() || name.replace(/^\d+/, "")[0];
    const atom = {
      id,
      res,
      name,
      heavy: elem !== "H" && elem !== "D",
      xyz: Vec3.create(+coords[0], +coords[1], +coords[2]),
    };
    atoms.set(id, atom);
    residue.atoms.push(atom);
  }
  if (!atoms.size || atoms.size > 10000)
    throw Error("Core 支持 1 至 10,000 个原子");
  return {
    pdb,
    residues,
    atoms,
    chains: [...new Set([...residues.values()].map((r) => r.chain))],
  };
}
export const residueId = (id: string) => id.split(":", 2).join(":");
export const scope = (ids: string[]) => [...new Set(ids.map(residueId))];
export function toggle(ids: string[], next: string[], add: boolean) {
  if (!add) return next;
  const result = new Set(ids);
  if (next.every((k) => result.has(k))) next.forEach((k) => result.delete(k));
  else next.forEach((k) => result.add(k));
  return [...result];
}
export function neighborhood(model: Model, center: string, radius: number) {
  const origin = model.atoms.get(center)?.xyz;
  if (!origin) return [];
  return [...model.residues.values()]
    .filter((r) => r.atoms.some((a) => Vec3.distance(origin, a.xyz) <= radius))
    .map((r) => r.id);
}
// Minimum non-hydrogen distance crossing the selection boundary for each external residue.
export function contacts(model: Model, ids: string[], cutoff = 4.5) {
  const inside = new Set(scope(ids));
  const selected = [...inside]
    .flatMap((k) => model.residues.get(k)?.atoms || [])
    .filter((a) => a.heavy);
  const hits = new Map<string, { from: string; to: string; d: number }>();
  if (!selected.length) return hits;
  for (const b of model.atoms.values()) {
    if (!b.heavy || inside.has(b.res)) continue;
    for (const a of selected) {
      const d = Vec3.distance(a.xyz, b.xyz);
      if (d <= cutoff && d < (hits.get(b.res)?.d ?? Infinity))
        hits.set(b.res, { from: a.id, to: b.id, d });
    }
  }
  return hits;
}
export function measure(model: Model, ids: string[]) {
  if (
    ids.length < 2 ||
    ids.length > 4 ||
    ids.some((id) => !model.atoms.has(id))
  )
    return;
  const [a, b, c, d] = ids.map((id) => model.atoms.get(id)!.xyz);
  if (!c) return Vec3.distance(a, b);
  const u = Vec3.sub(Vec3(), a, b),
    v = Vec3.sub(Vec3(), c, b);
  if (Vec3.magnitude(u) < 1e-9 || Vec3.magnitude(v) < 1e-9) return;
  if (
    d &&
    (Vec3.magnitude(Vec3.cross(Vec3(), u, v)) < 1e-9 ||
      Vec3.magnitude(Vec3.cross(Vec3(), v, Vec3.sub(Vec3(), d, c))) < 1e-9)
  )
    return;
  return (
    ((d ? Vec3.dihedralAngle(a, b, c, d) : Vec3.angle(u, v)) * 180) / Math.PI
  );
}
export function fit(current: Model, reference: Model) {
  const keys = [...current.atoms.keys()].filter(
    (k) =>
      k.endsWith(":CA") &&
      reference.atoms.has(k) &&
      amino[current.residues.get(residueId(k))!.name] &&
      amino[reference.residues.get(residueId(k))!.name],
  );
  if (keys.length < 3) return;
  function points(m: Model) {
    const p = MinimizeRmsd.Positions.empty(keys.length);
    keys.forEach((k, i) => {
      const v = m.atoms.get(k)!.xyz;
      p.x[i] = v[0];
      p.y[i] = v[1];
      p.z[i] = v[2];
    });
    return p;
  }
  const { rmsd, bTransform } = MinimizeRmsd.compute({
    a: points(current),
    b: points(reference),
  });
  if (!Number.isFinite(rmsd)) return;
  return { rmsd, bTransform, count: keys.length };
}
