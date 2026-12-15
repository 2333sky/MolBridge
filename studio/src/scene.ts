import { PluginContext } from "molstar/lib/mol-plugin/context";
import { DefaultPluginSpec } from "molstar/lib/mol-plugin/spec";
import { PluginBehaviors } from "molstar/lib/mol-plugin/behavior";
import { PluginConfig } from "molstar/lib/mol-plugin/config";
import {
  Bond,
  StructureElement,
  StructureProperties as P,
  Queries,
} from "molstar/lib/mol-model/structure";
import { StateTransforms } from "molstar/lib/mol-plugin-state/transforms";
import { Color } from "molstar/lib/mol-util/color";
import { SecondaryStructureColors } from "molstar/lib/mol-theme/color/secondary-structure";
import type { StructureBuilder } from "molstar/lib/mol-plugin-state/builder/structure";
import { measure, type Model, type fit } from "./model";

type Ref = Awaited<ReturnType<StructureBuilder["createStructure"]>>;
type Alignment = ReturnType<typeof fit>;
export type Style = "cartoon" | "ball-and-stick" | "surface";
function key(l: StructureElement.Location) {
  return (
    P.chain.auth_asym_id(l).trim() +
    ":" +
    P.residue.auth_seq_id(l) +
    P.residue.pdbx_PDB_ins_code(l).trim() +
    ":" +
    P.atom.auth_atom_id(l).trim()
  );
}
function lociOf(ref: Ref, ids: string[]) {
  const set = new Set(ids);
  return StructureElement.Loci.fromQuery(
    ref.data!,
    Queries.generators.atoms({
      atomTest(ctx) {
        const atom = key(ctx.element);
        return set.has(atom) || set.has(atom.slice(0, atom.lastIndexOf(":")));
      },
    }),
  );
}
const coil = Color(0x9ed6f2);
const colors = {
  ...SecondaryStructureColors,
  alphaHelix: Color(0x30dfc0),
  threeTenHelix: Color(0x48e0cd),
  piHelix: Color(0x58dbc5),
  betaStrand: Color(0x9989ff),
  betaTurn: coil,
  turn: coil,
  coil,
  bend: coil,
  dna: Color(0x78baff),
  rna: Color(0x59ecd2),
};
export async function scene(
  el: HTMLElement,
  pick: (atom: string, shift: boolean) => void,
  hover: (atom: string) => void,
) {
  const spec = DefaultPluginSpec();
  const B = PluginBehaviors;
  spec.behaviors = spec.behaviors.filter(
    (b) =>
      ![
        B.Camera.FocusLoci.id,
        B.Representation.FocusLoci.id,
        B.Representation.SelectLoci.id,
      ].includes(b.transformer.id),
  );
  spec.config = [[PluginConfig.General.AllowMajorPerformanceCaveat, true]];
  const plugin = new PluginContext(spec);
  await plugin.init();
  if (!(await plugin.mountAsync(el)))
    throw Error("无法初始化 Mol*，请启用 WebGL 2");
  const resize = new ResizeObserver(() => plugin.handleResize());
  resize.observe(el);
  const canvas = plugin.canvas3d!;
  canvas.setProps({
    transparentBackground: true,
    renderer: {
      backgroundColor: Color(0x111c2d),
      highlightColor: Color(0xffc454),
    },
    camera: { helper: { axes: { name: "off", params: {} } } },
    cameraResetDurationMs: 0,
  });
  plugin.managers.interactivity.setProps({ granularity: "element" });
  let active: Ref | undefined, ghost: Ref | undefined;
  function hit(loci: Parameters<typeof StructureElement.Loci.is>[0]) {
    if (Bond.isLoci(loci)) loci = Bond.toStructureElementLoci(loci);
    if (
      !StructureElement.Loci.is(loci) ||
      loci.structure.model !== active?.data?.model
    )
      return "";
    const l = StructureElement.Loci.getFirstLocation(loci);
    return l ? key(l) : "";
  }
  plugin.behaviors.interaction.click.subscribe(
    ({ current, modifiers, button }) => {
      if (button !== 1) return;
      const atom = hit(current.loci);
      if (atom) pick(atom, modifiers.shift);
    },
  );
  plugin.behaviors.interaction.hover.subscribe(({ current }) =>
    hover(hit(current.loci)),
  );
  const builder = plugin.builders.structure;
  async function render(model: Model, style: Style, alignment?: Alignment) {
    const raw = await plugin.builders.data.rawData({ data: model.pdb });
    const trajectory = await builder.parseTrajectory(raw, "pdb");
    const m = await builder.createModel(trajectory);
    let ref = await builder.createStructure(m, { name: "model", params: {} });
    if (alignment) {
      ref = await plugin
        .build()
        .to(ref)
        .apply(StateTransforms.Model.TransformStructureConformation, {
          transform: {
            name: "matrix",
            params: { data: alignment.bTransform, transpose: false },
          },
        })
        .commit();
    }
    const show = builder.representation;
    if (alignment) {
      const rep = await show.addRepresentation(ref, {
        type: style === "ball-and-stick" ? "ball-and-stick" : "cartoon",
        typeParams: { alpha: 0.48, ignoreHydrogens: true },
        color: "uniform",
        colorParams: { value: Color(0xff89ae) },
      });
      rep.data?.repr.setState({ pickable: false });
    } else if (style === "ball-and-stick") {
      await show.addRepresentation(ref, {
        type: "ball-and-stick",
        typeParams: { sizeFactor: 0.21 },
        color: "element-symbol",
      });
    } else {
      const polymer = await builder.tryCreateComponentStatic(ref, "polymer");
      if (polymer)
        await show.addRepresentation(polymer, {
          type: "cartoon",
          typeParams: { sizeFactor: 0.27, quality: "high" },
          color: "secondary-structure",
          colorParams: {
            saturation: 0,
            colors: { name: "custom", params: colors },
          },
        });
      const other = polymer
        ? await builder.tryCreateComponentStatic(ref, "ligand")
        : ref;
      if (other)
        await show.addRepresentation(other, {
          type: "ball-and-stick",
          color: "element-symbol",
        });
      if (polymer)
        for (const kind of ["ion", "branched", "water"] as const) {
          const comp = await builder.tryCreateComponentStatic(ref, kind);
          if (comp)
            await show.addRepresentation(comp, {
              type: "ball-and-stick",
              color: "element-symbol",
              typeParams: { sizeFactor: 0.22 },
            });
        }
      if (style === "surface") {
        const rep = await show.addRepresentation(ref, {
          type: "gaussian-surface",
          typeParams: { alpha: 0.27 },
          color: "uniform",
          colorParams: { value: Color(0x81c9e6) },
        });
        rep.data?.repr.setState({ pickable: false });
      }
    }
    return ref;
  }
  let highlights: string[] = [];
  async function highlight(model: Model, ids: string[]) {
    const old = highlights;
    highlights = [];
    if (ids.length)
      for (const ref of [active, ghost]) {
        if (!ref) continue;
        const loci = lociOf(ref, ids);
        if (StructureElement.Loci.isEmpty(loci)) continue;
        const component = await builder.tryCreateComponent(
          ref,
          {
            type: {
              name: "bundle",
              params: StructureElement.Bundle.fromLoci(loci),
            },
            label: "Selection",
            nullIfEmpty: true,
          },
          crypto.getRandomValues(new Uint32Array(1))[0].toString(),
        );
        if (!component) continue;
        highlights.push(component.ref);
        const rep = await builder.representation.addRepresentation(component, {
          type: "ball-and-stick",
          typeParams: {
            sizeFactor: ids.length > 20 ? 0.21 : 0.37,
            alpha: ref === active ? 1 : 0.65,
          },
          color: "uniform",
          colorParams: { value: Color(ref === active ? 0xffb434 : 0xff6093) },
        });
        if (ref === ghost) rep.data?.repr.setState({ pickable: false });
      }
    if (active && measure(model, ids) !== undefined) {
      const manager = plugin.managers.structure.measurement;
      const points = ids.map((k) => lociOf(active!, [k]));
      if (points.every((p) => StructureElement.Loci.size(p) === 1)) {
        const [a, b, c, d] = points;
        const options = {
          visualParams: {
            textColor: Color(0xffffff),
            linesColor: Color(0xffdb85),
          },
        };
        const marker = await (d
          ? manager.addDihedral(a, b, c, d, options)
          : c
            ? manager.addAngle(a, b, c, options)
            : manager.addDistance(a, b, options));
        if (marker) highlights.push(marker.selection.ref);
      }
    }
    if (old.length) {
      const update = plugin.build();
      old.forEach((id) => update.delete(id));
      await update.commit();
    }
  }
  let queue = Promise.resolve(),
    generation = 0;
  let previous: { model: Model; style: Style; reference?: Model } | undefined;
  return {
    update(
      model: Model,
      style: Style,
      ids: string[],
      reset: boolean,
      reference?: Model,
      alignment?: Alignment,
    ) {
      const version = ++generation;
      queue = queue
        .catch(() => {})
        .then(async () => {
          if (generation !== version) return;
          if (
            previous?.model !== model ||
            previous.style !== style ||
            previous.reference !== reference
          ) {
            const snapshot =
              previous && !reset ? canvas.camera.getSnapshot() : undefined;
            previous = undefined;
            active = ghost = undefined;
            highlights = [];
            await plugin.clear(false);
            active = await render(model, style);
            if (reference && alignment)
              ghost = await render(reference, style, alignment);
            previous = { model, style, reference };
            if (snapshot) plugin.managers.camera.setSnapshot(snapshot, 0);
            else
              plugin.managers.camera.focusSphere(active.data!.boundary.sphere, {
                durationMs: 0,
                extraRadius: 0,
              });
          }
          await highlight(model, ids);
        });
      return queue;
    },
    focus(ids: string[]) {
      if (active && ids.length)
        plugin.managers.camera.focusLoci(lociOf(active, ids), {
          minRadius: 7,
          extraRadius: 3,
        });
      else if (active) plugin.managers.camera.reset();
    },
    screenshot() {
      return el.querySelector("canvas")!.toDataURL("image/png");
    },
    dispose() {
      resize.disconnect();
      plugin.dispose();
    },
  };
}
