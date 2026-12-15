import { ColorTheme } from "molstar/lib/mol-theme/color";
import { Color } from "molstar/lib/mol-util/color";
import { ParamDefinition as PD } from "molstar/lib/mol-util/param-definition";
import {
  StructureElement,
  Bond,
  type Structure,
} from "molstar/lib/mol-model/structure";
import type { PluginUIContext } from "molstar/lib/mol-plugin-ui/context";
import type { StructureRef } from "molstar/lib/mol-plugin-state/manager/structure/hierarchy-state";
import { residue } from "./native-model";

const params = {
  range: PD.Numeric(10, { min: 0.01, max: 100000, step: 0.01 }),
  job: PD.Text("", { isHidden: true }),
};
const name = "tmol-score";
const datasets = new WeakMap<
  Structure,
  { job: string; scores: Map<string, number> }
>();
const missing = Color(0x999999);
const factory: ColorTheme.Factory<typeof params, "group"> = (ctx, props) => {
  const data = ctx.structure && datasets.get(ctx.structure.root);
  const l = StructureElement.Location.create(ctx.structure);
  return {
    factory,
    props,
    granularity: "group",
    color(location) {
      if (!data || data.job !== props.job) return missing;
      if (Bond.isLocation(location)) {
        l.unit = location.aUnit;
        l.element = l.unit.elements[location.aIndex];
      } else if (StructureElement.Location.is(location)) {
        l.unit = location.unit;
        l.element = location.element;
      } else return missing;
      const value = data.scores.get(residue(l));
      if (value === undefined) return missing;
      return Color.interpolate(
        Color(0xeeeeea),
        Color(value < 0 ? 0x2457b2 : 0xc43c35),
        Math.min(1, Math.abs(value) / props.range),
      );
    },
  };
};
export const scoreTheme: ColorTheme.Provider<typeof params> = {
  name,
  label: "TMOL · beta2016",
  category: ColorTheme.Category.Residue,
  factory,
  getParams: () => params,
  defaultValues: PD.getDefaultValues(params),
  isApplicable: (ctx) => !!ctx.structure && datasets.has(ctx.structure.root),
};
const previous = new WeakMap<object, { name: string; params: unknown }>();
export async function paint(
  plugin: PluginUIContext,
  ref: StructureRef,
  data?: { job: string; scores: Map<string, number>; range: number },
) {
  const root = ref.cell.obj!.data.root;
  if (data) datasets.set(root, data);
  const update = plugin.state.data.build();
  for (const c of ref.components)
    for (const r of c.representations) {
      const old = r.cell.transform.params?.colorTheme;
      if (!old) continue;
      if (data && old.name !== name) previous.set(r.cell, old);
      const next = data
        ? { name, params: { job: data.job, range: data.range } }
        : previous.get(r.cell);
      if (next && (data || old.name === name))
        update.to(r.cell).update((p) => {
          p.colorTheme = next;
        });
    }
  await update.commit();
}
