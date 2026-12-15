import { OrderedSet } from "molstar/lib/mol-data/int";
import {
  StructureElement,
  StructureProperties as P,
  Unit,
  Queries,
} from "molstar/lib/mol-model/structure";
import type { StructureRef } from "molstar/lib/mol-plugin-state/manager/structure/hierarchy-state";
import type { PluginUIContext } from "molstar/lib/mol-plugin-ui/context";
import { PluginStateObject as SO } from "molstar/lib/mol-plugin-state/objects";
import { MmcifFormat } from "molstar/lib/mol-model-formats/structure/mmcif";
import { PdbFormat } from "molstar/lib/mol-model-formats/structure/pdb";
import { amino } from "./model";

export function residue(l: StructureElement.Location) {
  return (
    P.chain.auth_asym_id(l).trim() +
    ":" +
    P.residue.auth_seq_id(l) +
    P.residue.pdbx_PDB_ins_code(l).trim()
  );
}
export function loci(ref: StructureRef, ids: Set<string>) {
  return StructureElement.Loci.fromQuery(
    ref.cell.obj!.data,
    Queries.generators.atoms({
      atomTest: (ctx) => ids.has(residue(ctx.element)),
    }),
  );
}
export function source(plugin: PluginUIContext, ref: StructureRef) {
  const s = ref.cell.obj!.data;
  if (
    s.models.length !== 1 ||
    ref.transform ||
    ref.model?.trajectory?.cell.obj?.data.frameCount !== 1 ||
    s.units.some(
      (u) =>
        !Unit.isAtomic(u) ||
        !u.conformation.operator.isIdentity ||
        u.conformation.operator.assembly,
    ) ||
    s.elementCount !== s.model.atomicHierarchy.atoms._rowCount
  )
    throw Error("仅计算单模型、未变换的完整非对称单元");
  const data = s.model.sourceData;
  if (!MmcifFormat.is(data)) throw Error("仅支持 PDB / mmCIF");
  const original = data.data.source;
  if (original && (!PdbFormat.is(original) || original.data.variant !== "pdb"))
    throw Error("仅支持标准 PDB");
  const format = original ? "pdb" : "cif";
  let cell = plugin.state.data.cells.get(ref.cell.transform.parent);
  while (
    cell &&
    cell.transform.parent !== cell.transform.ref &&
    !SO.Data.String.is(cell.obj)
  )
    cell = plugin.state.data.cells.get(cell.transform.parent);
  if (!SO.Data.String.is(cell?.obj))
    throw Error("请打开文本 PDB / mmCIF，二进制仅供浏览");
  const pdb = cell.obj.data.toString();
  const names = new Map<string, string>();
  const indices = new Map<string, number>();
  const l = StructureElement.Location.create(s);
  for (const u of s.units) {
    l.unit = u;
    for (let i = 0; i < OrderedSet.size(u.elements); i++) {
      const e = OrderedSet.getAt(u.elements, i);
      l.element = e;
      const id = residue(l),
        name = P.atom.label_comp_id(l),
        index = P.residue.key(l);
      if (
        !Object.hasOwn(amino, name) ||
        P.atom.label_alt_id(l).trim() ||
        id.length > 12 ||
        (indices.has(id) && indices.get(id) !== index)
      )
        throw Error("仅浏览 · 非标准组分、替代构象或标识歧义 " + id);
      indices.set(id, index);
      names.set(id, name);
    }
  }
  return { pdb, format, names, ref };
}

// Preview only the coordinates actually present in the source. The worker
// computes the authoritative shell after preparation, including hydrogens.
export function shellPreview(
  input: ReturnType<typeof source>,
  id: string,
  radius: number,
) {
  const s = input.ref.cell.obj!.data;
  const centers: number[][] = [];
  const points: Array<[string, number, number, number]> = [];
  const l = StructureElement.Location.create(s);
  for (const u of s.units) {
    l.unit = u;
    for (let i = 0; i < OrderedSet.size(u.elements); i++) {
      const e = OrderedSet.getAt(u.elements, i);
      l.element = e;
      const k = residue(l),
        { x, y, z } = u.model.atomicConformation;
      if (k === id) centers.push([x[e], y[e], z[e]]);
      points.push([k, x[e], y[e], z[e]]);
    }
  }
  const ids = new Set([id]);
  if (radius > 0)
    for (const [key, x, y, z] of points) {
      if (
        !ids.has(key) &&
        centers.some(
          ([a, b, c]) =>
            (x - a) ** 2 + (y - b) ** 2 + (z - c) ** 2 <= radius ** 2,
        )
      )
        ids.add(key);
    }
  return ids;
}
