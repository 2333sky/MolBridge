import {
  DefaultFocusLociBindings,
  FocusLoci,
} from "molstar/lib/mol-plugin/behavior/dynamic/camera";
import {
  Component,
  useState,
  useMemo,
  useEffect,
  useRef,
  useContext,
} from "react";
import { createPortal } from "react-dom";
import { createPluginUI } from "molstar/lib/mol-plugin-ui";
import { DefaultPluginUISpec } from "molstar/lib/mol-plugin-ui/spec";
import { PluginReactContext } from "molstar/lib/mol-plugin-ui/base";
import { renderReact18 } from "molstar/lib/mol-plugin-ui/react18";
import { PluginConfig } from "molstar/lib/mol-plugin/config";
import { Bond } from "molstar/lib/mol-model/structure/structure/unit/bonds";
import { StructureElement } from "molstar/lib/mol-model/structure";
import { paint, scoreTheme } from "./score-theme";
import { Activity, RefreshCw, Minimize2, Replace } from "lucide-react";
import "molstar/build/viewer/molstar.css";
import "./native.css";
import { Core, type Capabilities, type Job } from "./core";
import { source, residue, loci, shellPreview } from "./native-model";
import { amino } from "./model";
import { engines, initial, type Settings } from "./protocols";

type Target = { id: string; x: number; y: number };
type Result = { job: Job; rows: { id: string; score: string }[] };
const actions = ["Score", "Repack", "Minimize", "Mutate"] as const;
const icons = [Activity, RefreshCw, Minimize2, Replace];
class Controls extends Component {
  constructor(props = {}) {
    super(props);
  }
  render() {
    return <Modeling />;
  }
}
function Modeling() {
  const plugin = useContext(PluginReactContext),
    h = plugin.managers.structure.hierarchy;
  const [refs, setRefs] = useState(h.current.structures);
  const [key, select] = useState("");
  const ref = refs.find((r) => r.cell.transform.ref === key) ?? refs[0];
  const input = useMemo(() => {
    try {
      return ref ? source(plugin, ref) : "用 Open Files 打开 PDB 或 mmCIF";
    } catch (e) {
      return String(e);
    }
  }, [ref, ref?.version, plugin]);
  const active = typeof input === "string" ? undefined : input;
  const [connection, connect] = useState<{ core: Core; caps: Capabilities }>();
  const [error, report] = useState("");
  const [busy, status] = useState("");
  const [job, track] = useState<Job>();
  const [target, aim] = useState<Target>();
  const [local, edit] = useState<Settings>();
  const [global, configure] = useState({
    ...initial,
    action: "Score",
    global: true,
    shell: 0,
    steps: 100,
    stage: 100,
  });
  const [keyboard, choose] = useState("");
  const [results, save] = useState(new Map<string, Result>());
  const parents = useRef(new Map<string, { parent: string; job: Job }>());
  const current = ref?.cell.transform.ref;
  const result = results.get(current);
  const [scale, setScale] = useState("");
  const scores = useMemo(
    () => new Map(result?.rows.map((r) => [r.id, +r.score])),
    [result],
  );
  const range =
    +scale > 0
      ? +scale
      : Math.max(0.01, ...Array.from(scores.values(), Math.abs));
  const previous = parents.current.get(current)?.parent;
  const children = refs.filter(
    (r) => parents.current.get(r.cell.transform.ref)?.parent === current,
  );
  const preview = useMemo(
    () =>
      active && target && local && ["Mutate", "Repack"].includes(local.action)
        ? shellPreview(active, target.id, local.shell)
        : undefined,
    [active, target, local],
  );

  const dialog = useRef<HTMLDivElement>(null);
  const close = () => {
    choose("");
    aim(undefined);
    edit(undefined);
  };
  function open(id: string, x: number, y: number) {
    edit(undefined);
    aim({ id, x, y });
  }
  useEffect(() => {
    const sub = h.behaviors.selection.subscribe(({ hierarchy }) =>
      setRefs([...hierarchy.structures]),
    );
    return () => sub.unsubscribe();
  }, [h]);
  useEffect(() => {
    close();
    choose("");
  }, [current, ref?.version]);
  useEffect(() => {
    let down: PointerEvent | undefined;
    const events = new AbortController(),
      opts = { signal: events.signal, capture: true };
    const canvas = plugin.canvas3d?.webgl.gl.canvas;
    if (!(canvas instanceof HTMLCanvasElement)) return;
    document.addEventListener(
      "pointerdown",
      (e) => {
        if (dialog.current?.contains(e.target as Node)) return;
        close();
        down = e.target === canvas && e.button === 2 ? e : undefined;
      },
      opts,
    );
    document.addEventListener(
      "pointermove",
      (e) => {
        if (
          down &&
          Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) > 5
        )
          down = undefined;
      },
      opts,
    );
    canvas.addEventListener("contextmenu", (e) => e.preventDefault(), opts);
    window.addEventListener("resize", close, opts);
    document.addEventListener(
      "keydown",
      (e) => {
        if (e.key === "Escape") close();
      },
      opts,
    );
    document.addEventListener(
      "pointercancel",
      () => {
        down = undefined;
      },
      opts,
    );
    document.addEventListener(
      "pointerup",
      (e) => {
        if (
          down &&
          (e.timeStamp - down.timeStamp > 500 ||
            Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) > 4)
        )
          down = undefined;
      },
      opts,
    );
    const camera = plugin.canvas3d?.camera.stateChanged.subscribe(close);
    const click = plugin.behaviors.interaction.click.subscribe((e) => {
      if (!down || e.button !== 2) return;
      const { clientX, clientY } = down;
      down = undefined;
      const hit = e.current.loci;
      const l = StructureElement.Loci.is(hit)
        ? StructureElement.Loci.getFirstLocation(hit)
        : Bond.isLoci(hit) && hit.bonds.length
          ? StructureElement.Loci.getFirstLocation(
              Bond.toStructureElementLoci(hit),
            )
          : undefined;
      if (!l || !active || l.structure.root !== active.ref.cell.obj?.data.root)
        return;
      const id = residue(l);
      if (active.names.has(id)) open(id, clientX, clientY);
    });
    return () => {
      events.abort();
      click.unsubscribe();
      camera?.unsubscribe();
    };
  }, [plugin, active]);
  function switchTo(id: string) {
    const next = h.current.structures.find((s) => s.cell.transform.ref === id);
    if (!next) return;
    if (ref && ref !== next) h.toggleVisibility([ref], "hide");
    h.toggleVisibility([next], "show");
    select(id);
    close();
  }
  async function run(s: Settings, id?: string) {
    if (!active || !connection || busy) return;
    if (!h.current.structures.includes(ref) || (id && !active.names.has(id))) {
      report("目标已失效，请重新选择");
      close();
      return;
    }
    const { core } = connection;
    const action = s.action as keyof typeof engines.TMOL;
    const operation = engines.TMOL[action];
    const task = { operation, seed: s.seed, output_format: "cif" };
    const ids = id ? [id] : [...active.names.keys()];
    const opts =
      action === "Mutate"
        ? {
            replacements: [
              {
                residue: id,
                expected: active.names.get(id!),
                identity: s.target,
              },
            ],
            shell_angstrom: s.shell,
            chi_iterations: s.chi,
          }
        : action === "Repack"
          ? {
              ...(id ? { repack: ids } : { repack_all: true }),
              shell_angstrom: s.shell,
              chi_iterations: s.chi,
            }
          : action === "Relax"
            ? { repeats: s.repeats, iterations_per_stage: s.stage }
            : action === "Minimize"
              ? {
                  space: s.space,
                  max_iterations: s.steps,
                  movable_residues: id ? ids : undefined,
                }
              : {
                  per_residue: active.names.size <= 1024,
                  top_pairs: active.names.size <= 1024 ? 50 : 0,
                  interaction:
                    id && active.names.size > 1 && active.names.size <= 1024
                      ? {
                          left: ids,
                          right: [...active.names.keys()].filter(
                            (k) => k !== id,
                          ),
                        }
                      : undefined,
                };
    const parent = parents.current.get(current);
    const format = active.format;
    const pdb = parent
      ? { job_id: parent.job.id, artifact: "final." + format }
      : active.pdb;
    status("预检…");
    report("");
    track(undefined);
    try {
      const job = await core.execute(
        { pdb, format },
        { ...task, ...opts },
        (j) => {
          close();
          track(j);
          status(j.progress?.stage || j.status);
        },
      );
      close();
      track(undefined);
      status("校验结果…");
      let dest = current;
      const rows: Result["rows"] = [];
      if (job.artifacts["residues.csv"]) {
        let offset: number | null = 0;
        while (offset !== null) {
          const page = await (
            await core.request(
              "jobs/" + job.id + "/tables/residues?limit=100&offset=" + offset,
            )
          ).json();
          rows.push(...page.rows);
          offset = page.next_offset;
        }
        if (
          rows.length !== active.names.size ||
          new Set(rows.map((r) => r.id)).size !== rows.length ||
          rows.some(
            (r) => !active.names.has(r.id) || !Number.isFinite(+r.score),
          )
        )
          throw Error("评分残基映射错误");
      }
      if (
        !h.current.structures.some(
          (r) => r.cell === ref.cell && r.version === ref.version,
        )
      )
        throw Error("原结构已更改，未切换结果 · " + job.id);
      if (action !== "Score") {
        const text = new TextDecoder().decode(
          await core.artifact(job, "final.cif"),
        );
        const raw = await plugin.builders.data.rawData({
          data: text,
          label: action + " · " + job.id.slice(0, 8),
        });
        try {
          const b = plugin.builders.structure;
          const t = await b.parseTrajectory(raw, "mmcif");
          const model = await b.createModel(t);
          const structure = await b.createStructure(model, {
            name: "model",
            params: {},
          });
          await b.representation.applyPreset(structure, "auto");
          const next = h.current.structures.find(
            (r) => r.cell.transform.ref === structure.ref,
          )!;
          const checked = source(plugin, next);
          if (
            checked.names.size !== active.names.size ||
            [...active.names].some(
              ([k, v]) =>
                checked.names.get(k) !==
                (action === "Mutate" && id === k ? s.target : v),
            )
          )
            throw Error("输出残基身份不匹配");
          dest = structure.ref;
          parents.current.set(dest, { parent: current, job });
          switchTo(dest);
        } catch (e) {
          await plugin.state.data.build().delete(raw.ref).commit();
          throw e;
        }
      }
      save((old) => new Map(old).set(dest, { job, rows }));
    } catch (e) {
      report(String(e));
    } finally {
      status("");
      track(undefined);
    }
  }
  function form(s: Settings, change: (v: Settings) => void, id?: string) {
    const set = (key: keyof Settings, value: string | number) =>
      change({ ...s, [key]: value });
    const number = (
      label: string,
      k: keyof Settings,
      min: number,
      max: number,
      step = 1,
    ) => (
      <label>
        {label}
        <input
          type="number"
          required
          min={min}
          max={max}
          step={step}
          value={String(s[k])}
          onChange={(e) => set(k, e.target.valueAsNumber)}
        />
      </label>
    );
    const op = engines.TMOL[s.action as keyof typeof engines.TMOL];
    return (
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void run(s, id);
        }}
      >
        {id ? (
          <strong>
            {s.action} · {id}
          </strong>
        ) : (
          <label>
            全局操作
            <select
              value={s.action}
              onChange={(e) => set("action", e.target.value)}
            >
              {["Score", "Relax", "Minimize", "Repack"].map((a) => (
                <option key={a}>{a}</option>
              ))}
            </select>
          </label>
        )}
        {s.action === "Mutate" && (
          <label>
            替换为
            <select
              required
              value={s.target}
              onChange={(e) => set("target", e.target.value)}
            >
              <option disabled value="">
                选择目标
              </option>
              {Object.keys(amino).map((n) => (
                <option key={n} disabled={n === active?.names.get(id!)}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        )}
        {["Mutate", "Repack"].includes(s.action) && (
          <>
            {id && number("邻域 Å", "shell", 0, 12, 0.1)}
            {number("χ 迭代", "chi", 0, 200)}
            {id && preview && (
              <details>
                <summary>预计范围 · {preview.size} 个残基</summary>
                <small>仅按输入坐标估算</small>
                <div style={{ maxHeight: 70, overflow: "auto" }}>
                  {[...preview].join(", ")}
                </div>
              </details>
            )}
            <small>
              {id ? "邻域按建模后原子计算，含氢" : "保留序列，排除二硫键位点"}
            </small>
          </>
        )}
        {s.action === "Relax" && (
          <>
            <small>全局 FastRelax 会移动骨架</small>
            {number("重复", "repeats", 1, 3)}
            {number("每阶段迭代", "stage", 1, 200)}
          </>
        )}
        {s.action === "Minimize" && (
          <>
            <label>
              自由度
              <select
                value={s.space}
                onChange={(e) => set("space", e.target.value)}
              >
                <option>cartesian</option>
                <option>chi</option>
              </select>
            </label>
            {number("最大迭代", "steps", 1, 500)}
          </>
        )}
        {s.action === "Score" && (
          <small>
            全局评分 · 只读
            {active && active.names.size > 1024
              ? " · 无逐残基分解"
              : id
                ? " · 含目标与其余残基相互作用"
                : ""}
          </small>
        )}
        <details>
          <summary>Advanced</summary>
          {number("随机种子", "seed", 1, 2147483647)}
        </details>
        {id && error && <small>{error}</small>}
        {id && !connection && <small>请先在 TMOL Modeling 连接 Core</small>}
        <button
          className="run"
          disabled={
            !!busy ||
            !active ||
            !connection?.caps.operations.includes(op) ||
            (s.action === "Mutate" &&
              (!s.target || s.target === active.names.get(id!)))
          }
        >
          Run
        </button>
      </form>
    );
  }
  const summary = result?.job.summary;
  const canvas = plugin.canvas3d?.webgl.gl.canvas;
  const bounds =
    canvas instanceof HTMLCanvasElement
      ? canvas.getBoundingClientRect()
      : new DOMRect(0, 0, innerWidth, innerHeight);
  const clamp = (v: number, start: number, end: number, size: number) =>
    Math.max(start + 6, Math.min(v, end - size - 6));

  return (
    <div className="tm">
      <details open>
        <summary>TMOL Modeling</summary>
        {connection ? (
          <button
            disabled={!!busy}
            onClick={() => {
              close();
              connect(undefined);
            }}
          >
            {connection.caps.tmol_device} · beta2016 · 断开
          </button>
        ) : (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const core = new Core(
                String(new FormData(e.currentTarget).get("token")),
              );
              try {
                connect({ core, caps: await core.capabilities() });
                report("");
              } catch (e) {
                report(String(e));
              }
            }}
          >
            <input
              type="password"
              name="token"
              placeholder="Core 令牌"
              required
            />
            <button>连接</button>
          </form>
        )}
        {refs.length > 0 && (
          <select
            aria-label="结构版本"
            value={current}
            disabled={!!busy}
            onChange={(e) => switchTo(e.target.value)}
          >
            {refs.map((r, i) => (
              <option key={r.cell.transform.ref} value={r.cell.transform.ref}>
                v{i + 1} · {r.cell.obj?.data.label}{" "}
                {parents.current.get(r.cell.transform.ref)?.job.operation}
              </option>
            ))}
          </select>
        )}
        {typeof input === "string" ? (
          <p>{input}</p>
        ) : (
          <>
            <small>
              {input.format.toUpperCase()} · {input.names.size} 个残基 ·
              右键打开局部操作
            </small>
            <select
              aria-label="局部残基"
              disabled={!!busy}
              value={keyboard}
              onChange={(e) => {
                choose(e.target.value);
                if (e.target.value)
                  open(e.target.value, innerWidth / 2, innerHeight / 2);
              }}
            >
              <option value="">选择单个残基…</option>
              {[...input.names].map(([k, n]) => (
                <option key={k} value={k}>
                  {k} {n}
                </option>
              ))}
            </select>
            <div>
              {previous &&
                refs.some((r) => r.cell.transform.ref === previous) && (
                  <button disabled={!!busy} onClick={() => switchTo(previous)}>
                    ↶ Undo
                  </button>
                )}
              {children.map((child) => (
                <button
                  disabled={!!busy}
                  key={child.cell.transform.ref}
                  onClick={() => switchTo(child.cell.transform.ref)}
                >
                  Redo v{refs.indexOf(child) + 1} ↷
                </button>
              ))}
            </div>
            {form(global, configure)}
            <button
              onClick={() => {
                const a = document.createElement("a");
                a.href = URL.createObjectURL(new Blob([input.pdb]));
                a.download = "structure." + input.format;
                a.click();
                setTimeout(() => URL.revokeObjectURL(a.href), 1000);
              }}
            >
              导出 {input.format}
            </button>
          </>
        )}
      </details>
      {busy && (
        <p>
          {busy}{" "}
          {job && (
            <button
              onClick={() =>
                connection?.core.cancel(job.id).catch((e) => report(String(e)))
              }
            >
              Cancel
            </button>
          )}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {result && summary && (
        <details open>
          <summary>Jobs / Results · {result.job.operation}</summary>
          <small>
            {result.job.id} · {summary.engine_wall_s.toFixed(2)} s
          </small>
          <p>
            Score{" "}
            {summary.initial_score !== undefined &&
              summary.initial_score.toFixed(3) + " → "}
            {summary.score?.toFixed(3)} · 非自由能
          </p>
          {summary.interaction && (
            <p>Interaction {summary.interaction.score.toFixed(3)}</p>
          )}
          {summary.packed_residues && (
            <p>实际重排 {summary.packed_residues.join(", ")}</p>
          )}
          <small>
            {result.job.engine_version} · {summary.device} · 收敛未评估
          </small>
          <details>
            <summary>任务参数与结构差异</summary>
            <pre style={{ whiteSpace: "pre-wrap" }}>
              {JSON.stringify(
                { options: result.job.options, changes: summary.changes },
                null,
                2,
              )}
            </pre>
          </details>
          <details>
            <summary>加权分项</summary>
            {Object.entries(summary.weighted_terms ?? {}).map(([k, v]) => (
              <label key={k}>
                {k}
                <span>{v.toFixed(3)}</span>
              </label>
            ))}
          </details>
          {!!result.rows.length && (
            <details>
              <summary>逐残基评分</summary>
              <small>beta2016 score · 输入结构映射 · 灰色无数据</small>
              <label>
                固定 ±
                <input
                  type="number"
                  min="0.01"
                  step="any"
                  value={scale}
                  placeholder="自动范围"
                  onChange={(e) => setScale(e.target.value)}
                />
              </label>
              <div
                style={{
                  height: 8,
                  background: "linear-gradient(90deg,#2457b2,#eeeeea,#c43c35)",
                }}
              />
              <label>
                ≤ −{range.toFixed(2)}
                <span>0</span>
                <span>≥ {range.toFixed(2)}</span>
              </label>
              <button
                onClick={() =>
                  paint(plugin, ref, {
                    job: result.job.id,
                    scores,
                    range,
                  }).catch((e) => report(String(e)))
                }
              >
                应用评分着色
              </button>
              <button
                onClick={() =>
                  paint(plugin, ref).catch((e) => report(String(e)))
                }
              >
                恢复配色
              </button>
              {result.rows.map((r) => (
                <button
                  key={r.id}
                  onClick={() =>
                    plugin.managers.camera.focusLoci(loci(ref, new Set([r.id])))
                  }
                >
                  {r.id} · {(+r.score).toFixed(2)}
                </button>
              ))}
            </details>
          )}
        </details>
      )}
      {target &&
        active &&
        createPortal(
          <div
            ref={dialog}
            className="tm popup"
            role="dialog"
            aria-label="局部操作"
            style={{
              left: clamp(
                target.x - 120,
                bounds.left,
                bounds.right,
                local ? 480 : 240,
              ),
              top: clamp(
                target.y - 120,
                bounds.top,
                bounds.bottom,
                local ? 410 : 240,
              ),
              maxHeight: bounds.height - 12,
              maxWidth: bounds.width - 12,
            }}
            onPointerDown={(e) => e.stopPropagation()}
          >
            <div className="wheel">
              {actions.map((a, i) => {
                const Icon = icons[i];
                return (
                  <button
                    key={a}
                    style={{ transform: "rotate(" + i * 90 + "deg)" }}
                    onClick={() =>
                      edit({
                        ...initial,
                        action: a,
                        space: "chi",
                        target: "",
                      })
                    }
                  >
                    <span style={{ transform: "rotate(" + -i * 90 + "deg)" }}>
                      <Icon size={17} />
                      {a}
                    </span>
                  </button>
                );
              })}
              <button className="center" onClick={close}>
                v{refs.indexOf(ref) + 1}
                <br />
                {active.names.get(target.id)}
                <br />
                {target.id}
              </button>
            </div>
            {local && form(local, edit, target.id)}
          </div>,
          document.body,
        )}
    </div>
  );
}

const spec = DefaultPluginUISpec();
// Reserve only secondary clicks. Trackball drag bindings are independent.
const focus = spec.behaviors.find((b) => b.transformer.id === FocusLoci.id);
if (focus)
  focus.defaultParams = {
    ...focus.defaultParams,
    bindings: Object.fromEntries(
      Object.entries(DefaultFocusLociBindings).map(([key, b]) => [
        key,
        { ...b, triggers: b.triggers.filter((t) => t.buttons !== 2) },
      ]),
    ),
  };
spec.layout = {
  initial: {
    controlsDisplay: "reactive",
    isExpanded: false,
    showControls: true,
  },
};
spec.components = { ...spec.components, remoteState: "none" };
spec.config = [
  ...(spec.config ?? []),
  [PluginConfig.General.AllowMajorPerformanceCaveat, true],
];
void createPluginUI({
  target: document.getElementById("root")!,
  spec,
  render: renderReact18,
  onBeforeUIRender: (ctx) => {
    ctx.representation.structure.themes.colorThemeRegistry.add(scoreTheme);
    ctx.customStructureControls.set("tmol", Controls);
  },
});
