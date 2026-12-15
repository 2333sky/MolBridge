import { scope, amino, type Model } from "./model";
import type { Task } from "./core";

export const engines = {
  TMOL: {
    Mutate: "tmol.edit",
    Repack: "tmol.edit",
    Minimize: "tmol.minimize",
    Relax: "tmol.relax",
    Score: "tmol.score",
  },
  OpenMM: {
    Minimize: "openmm.minimize",
    Energy: "openmm.energy",
    Torsion: "openmm.edit",
    Prepare: "openmm.edit",
  },
};
export type Engine = keyof typeof engines;
export const initial = {
  engine: "TMOL" as Engine,
  action: "Mutate",
  target: "SER",
  shell: 4,
  chi: 8,
  steps: 50,
  global: false,
  space: "cartesian",
  repeats: 1,
  stage: 30,
  tolerance: 10,
  trace: false,
  solvent: "gbn2",
  ph: 7,
  hydrogen: true,
  angle: 60,
  repair: true,
  water: false,
  seed: 42,
};
export type Settings = typeof initial;
export function protocol(m: Model, ids: string[], s: Settings): Task {
  const selected = scope(ids);
  const op = (engines[s.engine] as Record<string, string>)[s.action];
  if (!op) throw Error("未知操作");
  const base = { operation: op, seed: s.seed };
  const requireSelection = () => {
    if (!selected.length) throw Error("请先选择残基");
  };
  if (s.action === "Mutate" || s.action === "Repack") {
    requireSelection();
    const pack = { ...base, shell_angstrom: s.shell, chi_iterations: s.chi };
    if (s.action === "Repack") return { ...pack, repack: selected };
    if (selected.length > 32) throw Error("一次最多替换 32 个残基");
    return {
      ...pack,
      replacements: selected.map((residue) => {
        const expected = m.residues.get(residue)!.name;
        if (!amino[expected] || expected === s.target)
          throw Error(residue + " 需要选择不同的标准氨基酸");
        return { residue, expected, identity: s.target };
      }),
    };
  }
  if (s.action === "Relax")
    return { ...base, repeats: s.repeats, iterations_per_stage: s.stage };
  if (s.action === "Score") {
    const chosen = new Set(selected);
    const right = [...m.residues.keys()].filter((id) => !chosen.has(id));
    const pairs = selected.length * right.length;
    return {
      ...base,
      ...(m.residues.size <= 1024
        ? {
            per_residue: true,
            top_pairs: 50,
            ...(pairs && pairs <= 8192
              ? { interaction: { left: selected, right } }
              : {}),
          }
        : {}),
    };
  }
  if (s.action === "Torsion") {
    if (ids.length !== 4 || ids.some((id) => !m.atoms.has(id)))
      throw Error("按顺序选择四个相连原子");
    return {
      ...base,
      moves: [{ kind: "torsion", atoms: ids, degrees: s.angle }],
    };
  }
  if (s.action === "Prepare") {
    if (!s.water && !s.repair) throw Error("请选择预处理操作");
    return { ...base, repair_missing_heavy: s.repair, delete_water: s.water };
  }
  const mm = {
    ...base,
    solvent: s.solvent,
    add_hydrogens: s.hydrogen,
    ph: s.ph,
  };
  if (s.action === "Energy") return { ...mm, components: true };
  if (!s.global) requireSelection();
  return {
    ...(s.engine === "OpenMM"
      ? { ...mm, tolerance_kj_mol_nm: s.tolerance, trace_minimization: s.trace }
      : { ...base, space: s.space }),
    max_iterations: s.steps,
    ...(s.global ? {} : { movable_residues: selected }),
  };
}
