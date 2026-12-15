import {
  ArrowRight,
  Shuffle,
  Replace,
  Activity,
  ChartNoAxesColumn,
  Layers,
  Rotate3D,
  Wand2,
  Play,
  LoaderCircle,
  Settings2,
  X,
  Focus,
  type LucideIcon,
} from "lucide-react";
import { amino, scope, measure, type Model } from "./model";
import { engines, type Settings, type Engine, protocol } from "./protocols";
import type { Job, Capabilities, Task } from "./core";

const icons: Record<string, LucideIcon> = {
  Mutate: Replace,
  Repack: Shuffle,
  Relax: Layers,
  Minimize: Activity,
  Score: ChartNoAxesColumn,
  Energy: ChartNoAxesColumn,
  Torsion: Rotate3D,
  Prepare: Wand2,
};
type Props = {
  model: Model;
  ids: string[];
  select: (ids: string[]) => void;
  focus: () => void;
  s: Settings;
  change: (s: Settings) => void;
  run: (task: Task) => void;
  caps?: Capabilities;
  pending?: Job;
  busy: boolean;
  cancel: () => void;
};
export function Editor({
  model,
  ids,
  select,
  focus,
  s,
  change,
  run,
  caps,
  pending,
  busy,
  cancel,
}: Props) {
  const selected = scope(ids);
  const set = (patch: Partial<Settings>) => change({ ...s, ...patch });
  const { action, engine } = s;
  const pack = action === "Mutate" || action === "Repack";
  const mm = engine === "OpenMM";
  let task: Task | undefined,
    err = "";
  try {
    task = protocol(model, ids, s);
    if (caps && !caps.operations.includes(task.operation))
      err = "服务器未安装此操作所需的引擎";
  } catch (e) {
    err = (e as Error).message;
  }
  const first = model.residues.get(selected[0]);
  function number(
    field: keyof Settings,
    label: string,
    min: number,
    max: number,
    step = 1,
  ) {
    return (
      <label className="line">
        {label}
        <input
          type="number"
          required
          min={min}
          max={max}
          step={step}
          value={Number(s[field])}
          onChange={(e) => set({ [field]: +e.target.value })}
        />
      </label>
    );
  }
  return (
    <form
      className="editor"
      onSubmit={(e) => {
        e.preventDefault();
        if (task && !err && !busy) run(task);
      }}
    >
      <fieldset className="scroll" disabled={busy}>
        <section>
          <div className="line">
            <h3>
              当前选区 <small>{selected.length} 残基</small>
            </h3>
            <button
              type="button"
              title="聚焦选区"
              onClick={focus}
              disabled={!ids.length}
            >
              <Focus size={16} />
            </button>
          </div>
          <div className="chips">
            {ids.length ? (
              ids.map((id) => {
                const r =
                  model.residues.get(id) ??
                  model.residues.get(model.atoms.get(id)!.res)!;
                return (
                  <button
                    type="button"
                    key={id}
                    onClick={() => select(ids.filter((i) => i !== id))}
                  >
                    <i />
                    {r.name} {r.num} · {r.chain || "∅"}{" "}
                    {model.atoms.get(id)?.name}
                    <X size={13} />
                  </button>
                );
              })
            ) : (
              <span className="muted">点击结构或下方序列进行选择</span>
            )}
          </div>
        </section>
        <section>
          <div className="line">
            <h3>计算引擎</h3>
            <div className="switch">
              {Object.keys(engines).map((name) => (
                <button
                  type="button"
                  key={name}
                  className={engine === name ? "on" : ""}
                  onClick={() =>
                    set({
                      engine: name as Engine,
                      action: name === "TMOL" ? "Mutate" : "Minimize",
                    })
                  }
                >
                  {name}
                </button>
              ))}
            </div>
          </div>
          <div className="actions">
            {Object.keys(engines[engine]).map((name) => {
              const Icon = icons[name];
              return (
                <button
                  type="button"
                  key={name}
                  className={name === action ? "on" : ""}
                  onClick={() => set({ action: name })}
                >
                  <Icon size={19} />
                  {name}
                </button>
              );
            })}
          </div>
        </section>
        <section className="params">
          <h3>
            {
              {
                Mutate: "残基突变",
                Repack: "侧链重排",
                Score: "结构评分",
                Minimize: "能量最小化",
                Relax: "全局松弛",
                Energy: "单点势能",
                Torsion: "二面角编辑",
                Prepare: "结构预处理",
              }[action]
            }
            <small>{action}</small>
          </h3>
          {action === "Mutate" && (
            <>
              <div className="mutation">
                <div>
                  <span>起始残基</span>
                  <b>
                    {selected.length > 1
                      ? selected.length + " 个位点"
                      : first
                        ? first.name + " " + first.num
                        : "未选择"}
                  </b>
                </div>
                <ArrowRight size={17} />
                <label>
                  替换为
                  <select
                    aria-label="替换为"
                    value={s.target}
                    onChange={(e) => set({ target: e.target.value })}
                  >
                    {Object.entries(amino).map(([a, c]) => (
                      <option key={a} value={a}>
                        {a} · {c}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {selected.length > 1 && <p>全部选中位点将替换为同一种氨基酸。</p>}
            </>
          )}
          {pack && (
            <>
              <label>
                <div className="line">
                  重排半径 <b className="value">{s.shell.toFixed(1)} Å</b>
                </div>
                <input
                  aria-label="重排半径"
                  type="range"
                  min="0"
                  max="12"
                  step="0.5"
                  value={s.shell}
                  onChange={(e) => set({ shell: +e.target.value })}
                />
                <div className="line scale">
                  <span>0 Å</span>
                  <span>12 Å</span>
                </div>
              </label>
              {number("chi", "χ 角优化步数", 0, 200)}
              <p>
                按建模后原子距离扩展重排范围，含氢。设为 0 时仅重排所选残基。
              </p>
            </>
          )}
          {action === "Minimize" && (
            <>
              <label className="line">
                移动范围
                <select
                  aria-label="移动范围"
                  value={s.global ? "all" : "local"}
                  onChange={(e) => set({ global: e.target.value === "all" })}
                >
                  <option value="local">仅选中残基</option>
                  <option value="all">全结构</option>
                </select>
              </label>
              {!mm && (
                <label className="line">
                  优化空间
                  <select
                    value={s.space}
                    onChange={(e) => set({ space: e.target.value })}
                  >
                    <option value="cartesian">笛卡尔坐标</option>
                    <option value="chi">侧链 χ 角</option>
                  </select>
                </label>
              )}
              {number("steps", "最大迭代步数", 1, mm ? 5000 : 500)}
              {mm && (
                <>
                  {number("tolerance", "力容差 (kJ/mol/nm)", 0.1, 1000, 0.1)}
                  <label>
                    <input
                      type="checkbox"
                      checked={s.trace}
                      onChange={() => set({ trace: !s.trace })}
                    />{" "}
                    保存最小化轨迹表
                  </label>
                </>
              )}
            </>
          )}
          {action === "Relax" && (
            <>
              <p>FastRelax 将重排和优化全结构，包括未选中的区域。</p>
              {number("repeats", "重复次数", 1, 3)}
              {number("stage", "每阶段迭代步数", 1, 200)}
            </>
          )}
          {action === "Score" && (
            <p>
              计算全结构 beta2016 评分。
              {model.residues.size <= 1024
                ? "同时分解各残基和残基对。"
                : "残基数超过分解上限。"}
              {task?.interaction
                ? "另计算选区与其余残基的交叉评分。"
                : "选择非空子集，交叉对数不超过 8192 时可分解组间作用。"}
            </p>
          )}
          {mm && ["Energy", "Minimize"].includes(action) && (
            <>
              <label className="line">
                ff14SB · 溶剂
                <select
                  value={s.solvent}
                  onChange={(e) => set({ solvent: e.target.value })}
                >
                  {["vacuum", "obc2", "gbn2"].map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={s.hydrogen}
                  onChange={() => set({ hydrogen: !s.hydrogen })}
                />{" "}
                补氢
              </label>
              {s.hydrogen && number("ph", "pH", 0, 14, 0.1)}
            </>
          )}
          {action === "Torsion" && (
            <>
              <p>
                在原子模式按顺序点选四个成键原子。绕中间键旋转第四个原子所在的整个连通分量。编辑后请检查碰撞。
              </p>
              <b>当前角度 {measure(model, ids)?.toFixed(1) ?? "—"}°</b>
              {number("angle", "目标角度 (°)", -180, 180, 0.1)}
            </>
          )}
          {action === "Prepare" && (
            <>
              <label>
                <input
                  type="checkbox"
                  checked={s.repair}
                  onChange={() => set({ repair: !s.repair })}
                />{" "}
                修复缺失重原子
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={s.water}
                  onChange={() => set({ water: !s.water })}
                />{" "}
                去除水分子
              </label>
              <p>作用于全结构。拓扑重写可能改变编号和注释。</p>
            </>
          )}
          <details>
            <summary>
              <Settings2 size={15} />
              高级设置
            </summary>
            {number("seed", "随机种子", 1, 2147483647)}
          </details>
        </section>
      </fieldset>
      <footer>
        {err && <p>{err}</p>}
        {busy ? (
          <div className="line">
            <LoaderCircle className="spin" size={18} />
            {pending?.progress?.stage || pending?.status || "预检中"}
            <button type="button" disabled={!pending} onClick={cancel}>
              取消计算
            </button>
          </div>
        ) : (
          <button className="primary" disabled={!!err} type="submit">
            <Play size={16} fill="currentColor" />
            运行 {action}
          </button>
        )}
      </footer>
    </form>
  );
}
