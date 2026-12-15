import { useState, useRef, useEffect, useMemo } from "react";
import { createRoot } from "react-dom/client";
import {
  Undo2,
  Redo2,
  Upload,
  Download,
  ChevronDown,
  LocateFixed,
  Expand,
  Camera,
  RotateCcw,
  Atom,
  Box,
  Link2,
  Target,
  Plus,
  MousePointer2,
  SlidersHorizontal,
  ChartSpline,
  History,
  Server,
  X,
  Layers2,
  LoaderCircle,
  Check,
  ArrowUpRight,
  Eye,
  Trash2,
  HelpCircle,
} from "lucide-react";
import "@fontsource-variable/inter/index.css";
import "./style.css";
import ubiquitin from "../../tests/data/1UBQ.pdb?raw";
import crambin from "../../tests/data/1CRN.pdb?raw";
import {
  amino,
  fit,
  parse,
  neighborhood,
  residueId,
  scope,
  toggle,
  type Model,
} from "./model";
import {
  Core,
  type Capabilities,
  type Revision,
  type Task,
  type Job,
} from "./core";
import { scene, type Style } from "./scene";
import { Editor } from "./Editor";
import { Analysis } from "./Analysis";
import { initial } from "./protocols";

const demo = parse(ubiquitin);
const modes = ["原子", "残基", "链", "邻域"] as const;
type Mode = (typeof modes)[number];
const tabs = ["建模", "分析", "历史"];
const styles = { cartoon: "丝带", "ball-and-stick": "球棍", surface: "表面" };
function save(href: string, name: string) {
  const a = document.createElement("a");
  a.href = href;
  a.download = name;
  a.click();
}
function download(data: string | ArrayBuffer, name: string) {
  const url = URL.createObjectURL(new Blob([data]));
  save(url, name);
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}
function start(model: Model, selection: string[]): Revision {
  return { model, label: "原始结构", selection };
}
function App() {
  const [name, setName] = useState("1UBQ");
  const [history, setHistory] = useState<Revision[]>([start(demo, ["A:6"])]);
  const [index, setIndex] = useState(0);
  const revision = history[index],
    model = revision.model;
  const [ids, select] = useState<string[]>(revision.selection);
  const [mode, setMode] = useState<Mode>("残基"),
    [radius, setRadius] = useState(5),
    [multi, setMulti] = useState(false);
  const [settings, change] = useState(initial);
  const [tab, setTab] = useState(0),
    [menu, setMenu] = useState(""),
    [error, fail] = useState("");
  const [style, setStyle] = useState<Style>("cartoon"),
    [hover, setHover] = useState("");
  const [external, setExternal] = useState<{ name: string; model: Model }>();
  const [overlay, setOverlay] = useState(-1);
  const [core, setCore] = useState<Core>(),
    [caps, setCaps] = useState<Capabilities>(),
    [online, setOnline] = useState(false);
  const [pending, setPending] = useState<Job>(),
    [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true),
    [view, setView] = useState<Awaited<ReturnType<typeof scene>>>();
  const canvas = useRef<HTMLDivElement>(null),
    file = useRef<HTMLInputElement>(null),
    refFile = useRef<HTMLInputElement>(null);
  const [expanded, expand] = useState(false);
  const [linking, setLinking] = useState(false);
  const reference = overlay === -2 ? external?.model : history[overlay]?.model;
  const aligned = useMemo(
    () => (reference ? fit(model, reference) : undefined),
    [model, reference],
  );
  const reset = useRef(true);
  const selected = new Set(scope(ids));
  function report(e: unknown) {
    fail(e instanceof Error ? e.message : String(e));
  }
  function pick(id: string, shift = false, sequence = false) {
    if (busy) return;
    const r = model.residues.get(residueId(id));
    if (!r) return;
    let next = [r.id];
    if (!sequence) {
      if (!model.atoms.has(id)) return;
      if (mode === "链")
        next = [...model.residues.values()]
          .filter((x) => x.chain === r.chain)
          .map((x) => x.id);
      if (mode === "原子") next = [id];
      if (mode === "邻域") next = neighborhood(model, id, radius);
    }
    select((old) =>
      toggle(
        mode === "原子" && multi
          ? old.filter((k) =>
              sequence ? model.residues.has(k) : model.atoms.has(k),
            )
          : old,
        next,
        multi || shift,
      ),
    );
  }
  const pickRef = useRef(pick);
  pickRef.current = pick;
  useEffect(() => {
    fetch("/health", { cache: "no-store" })
      .then((r) => r.ok && r.json())
      .then((v) => setOnline(v.status === "ok"))
      .catch(() => {});
    scene(canvas.current!, (id, shift) => pickRef.current(id, shift), setHover)
      .then(setView)
      .catch((e) => {
        report(e);
        setLoading(false);
      });
  }, []);
  useEffect(() => {
    if (!view) return;
    let live = true;
    setLoading(true);
    view
      .update(
        model,
        style,
        ids,
        reset.current,
        aligned ? reference : undefined,
        aligned,
      )
      .then(() => {
        if (live) reset.current = false;
      })
      .catch(report)
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [view, model, style, ids, reference, aligned]);
  useEffect(() => {
    const close = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenu("");
        expand(false);
      }
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, []);
  function open(pdb: string, label: string, isRef = false) {
    try {
      const next = parse(pdb);
      if (isRef) {
        setExternal({ name: label, model: next });
        setOverlay(-2);
      } else {
        const first =
          next === demo || pdb === ubiquitin
            ? "A:6"
            : next.residues.keys().next().value!;
        reset.current = true;
        const fresh = start(next, [first]);
        setHistory([fresh]);
        setIndex(0);
        select(fresh.selection);
        setName(label);
        setStyle("cartoon");
        setTab(0);
        setHover("");
        setOverlay(-1);
        setExternal(undefined);
        setMode("残基");
        setMulti(false);
        change(initial);
      }
      fail("");
      setMenu("");
    } catch (e) {
      report(e);
    }
  }
  async function read(f?: File, isRef = false) {
    if (!f || busy) return;
    try {
      if (f.size > 1000000) throw Error("文件超过 1 MB");
      const pdb = await f.text();
      if (
        !isRef &&
        history.length > 1 &&
        !window.confirm("打开新结构会清空本次编辑历史，继续吗？")
      )
        return;
      open(pdb, f.name.replace(/\.pdb$/i, ""), isRef);
    } catch (e) {
      report(e);
    }
  }
  function jump(i: number) {
    if (busy || !history[i]) return;
    const h = history[i];
    setIndex(i);
    select(
      h.selection.filter(
        (id) => h.model.residues.has(id) || h.model.atoms.has(id),
      ),
    );
    setOverlay(-1);
    fail("");
  }
  async function connect(token: string) {
    setLinking(true);
    fail("");
    try {
      const client = new Core(token.trim());
      const info = await client.capabilities();
      setCore(client);
      setCaps(info);
      setOnline(true);
      setMenu("");
    } catch (e) {
      report(e);
    } finally {
      setLinking(false);
    }
  }
  async function run(task: Task) {
    if (!core) {
      setMenu("connect");
      return;
    }
    setBusy(true);
    fail("");
    try {
      const result = await core.run(revision, task, setPending);
      const label =
        settings.action +
        (settings.action === "Mutate"
          ? " · " + scope(ids).join(", ") + " → " + settings.target
          : "");
      const updated = { ...result, label, selection: ids };
      setHistory([...history.slice(0, index + 1), updated]);
      setIndex(index + 1);
      setOverlay(result.model === model ? -1 : index);
      select(
        ids.filter(
          (id) => result.model.residues.has(id) || result.model.atoms.has(id),
        ),
      );
      setTab(1);
    } catch (e) {
      report(e);
    } finally {
      setPending(undefined);
      setBusy(false);
    }
  }
  function chooseMode(next: Mode) {
    setMode(next);
    setMulti(next === "原子");
    select([]);
    if (next === "原子") setStyle("ball-and-stick");
    else if (mode === "原子") setStyle("cartoon");
  }
  function downloadArtifact(n: string) {
    if (!core) {
      setMenu("connect");
      return;
    }
    if (revision.job)
      core
        .artifact(revision.job, n)
        .then((data) => download(data, n))
        .catch(report);
  }
  const title =
    history[0].model.pdb === ubiquitin
      ? "Ubiquitin · "
      : history[0].model.pdb === crambin
        ? "Crambin · "
        : "";
  const menuToggle = (key: string) => setMenu(menu === key ? "" : key);
  const hovered = model.atoms.get(hover);
  return (
    <main
      className={expanded ? "expanded" : ""}
      onClick={() => {
        if (["files", "style", "compare"].includes(menu)) setMenu("");
      }}
    >
      <header>
        <div className="brand">
          <svg
            viewBox="0 0 36 36"
            width="34"
            height="34"
            fill="none"
            stroke="currentColor"
            strokeWidth="3.2"
          >
            <path d="M6 24V12l12-7 12 7v12l-12 7-12-7 24-12M6 12l12 7v12" />
            {[
              [6, 12],
              [30, 12],
              [18, 31],
            ].map(([x, y]) => (
              <circle key={x} cx={x} cy={y} r="3.3" fill="white" />
            ))}
          </svg>
          MolBridge <span>Studio</span>
        </div>
        <div className="divider" />
        <div className="relative" onClick={(e) => e.stopPropagation()}>
          <button
            className="file"
            disabled={busy}
            onClick={() => menuToggle("files")}
          >
            <Box size={17} />
            <strong>{name}</strong>
            <ChevronDown size={14} />
          </button>
          {menu === "files" && (
            <div className="popover">
              <button onClick={() => file.current?.click()}>
                <Upload />
                打开本地 PDB
              </button>
              {[
                ["1UBQ", "Ubiquitin", ubiquitin],
                ["1CRN", "Crambin", crambin],
              ].map(([n, t, p]) => (
                <button
                  key={n}
                  onClick={() => {
                    if (
                      history.length === 1 ||
                      confirm("打开示例会清空本次历史，继续吗？")
                    )
                      open(p, n);
                  }}
                >
                  {n} · {t}
                </button>
              ))}
            </div>
          )}
        </div>
        <button
          className="tool"
          title="导入 PDB"
          disabled={busy}
          onClick={() => file.current?.click()}
        >
          <Upload />
        </button>
        <input
          hidden
          type="file"
          accept=".pdb,.ent"
          ref={file}
          onChange={(e) => {
            read(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
        <input
          hidden
          type="file"
          accept=".pdb,.ent"
          ref={refFile}
          onChange={(e) => {
            read(e.target.files?.[0], true);
            e.target.value = "";
          }}
        />
        <div className="divider" />
        <button
          className="tool"
          title="撤销"
          disabled={!index || busy}
          onClick={() => jump(index - 1)}
        >
          <Undo2 />
        </button>
        <button
          className="tool"
          title="重做"
          disabled={index === history.length - 1 || busy}
          onClick={() => jump(index + 1)}
        >
          <Redo2 />
        </button>
        <div className="grow" />
        <button
          className="tool help"
          title="操作帮助"
          onClick={() => setMenu("help")}
        >
          <HelpCircle />
        </button>
        <button
          className="server"
          disabled={busy}
          onClick={() => setMenu("connect")}
        >
          <i className={online ? "online" : ""} />
          {core
            ? "Core · " + caps?.version
            : online
              ? "连接 Core"
              : "Core 离线"}
        </button>
        <button
          className="export"
          onClick={() => download(model.pdb, name + "-v" + index + ".pdb")}
        >
          <Download size={16} />
          导出 PDB
        </button>
      </header>
      <div className="work">
        <div className="left">
          <div
            className="viewport"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              read(e.dataTransfer.files[0]);
            }}
          >
            <div className="mol" ref={canvas} />
            <div className="topbar">
              <div className="floating modes">
                {modes.map((m, i) => {
                  const Icon = [Atom, Box, Link2, Target][i];
                  return (
                    <button
                      className={m === mode ? "active" : ""}
                      key={m}
                      disabled={busy}
                      onClick={() => chooseMode(m)}
                    >
                      <Icon />
                      {m}
                    </button>
                  );
                })}
                <em />
                <button
                  title="多选或切换 (Shift)"
                  className={multi ? "active" : ""}
                  onClick={() => setMulti(!multi)}
                >
                  <Plus />
                </button>
                <button
                  title="清空选区"
                  disabled={busy || !ids.length}
                  onClick={() => select([])}
                >
                  <Trash2 />
                </button>
              </div>
              <div className="relative" onClick={(e) => e.stopPropagation()}>
                <button
                  className="floating compare"
                  onClick={() => menuToggle("compare")}
                >
                  <Layers2 />
                  叠合对比
                  <ChevronDown size={13} />
                </button>
                {menu === "compare" && (
                  <div className="popover right">
                    <button
                      disabled={busy}
                      onClick={() => {
                        setMenu("");
                        refFile.current?.click();
                      }}
                    >
                      <Upload />
                      选择参考 PDB
                    </button>
                    {external && (
                      <button
                        onClick={() => {
                          setOverlay(-2);
                          setMenu("");
                        }}
                      >
                        {external.name}
                      </button>
                    )}
                    {history.map(
                      (h, i) =>
                        i !== index && (
                          <button
                            key={i}
                            onClick={() => {
                              setOverlay(i);
                              setMenu("");
                            }}
                          >
                            V{i} · {h.label}
                          </button>
                        ),
                    )}
                  </div>
                )}
              </div>
            </div>
            {mode === "邻域" && (
              <div className="floating radius">
                半径
                <input
                  aria-label="邻域半径"
                  type="range"
                  min={1}
                  max={15}
                  step={0.5}
                  value={radius}
                  onChange={(e) => setRadius(+e.target.value)}
                />
                {radius} Å · 点击中心原子
              </div>
            )}
            <div
              className="floating tools"
              onClick={(e) => e.stopPropagation()}
            >
              <button title="重置视角" onClick={() => view?.focus([])}>
                <RotateCcw />
              </button>
              <button title="定位选区" onClick={() => view?.focus(ids)}>
                <LocateFixed />
              </button>
              <button title="显示样式" onClick={() => menuToggle("style")}>
                <Eye />
              </button>
              {menu === "style" && (
                <div className="popover side">
                  {Object.entries(styles).map(([k, v]) => (
                    <button
                      key={k}
                      onClick={() => {
                        setStyle(k as Style);
                        setMenu("");
                      }}
                    >
                      {v}
                      {style === k && <Check />}
                    </button>
                  ))}
                </div>
              )}
              <button
                title="保存图片"
                onClick={() => view && save(view.screenshot(), name + ".png")}
              >
                <Camera />
              </button>
              <button title="展开视图" onClick={() => expand(!expanded)}>
                <Expand />
              </button>
            </div>
            {loading && (
              <div className="loading">
                <LoaderCircle className="spin" size={18} />
                Mol*
              </div>
            )}
            {reference && (
              <div className="overlay">
                <i />
                {overlay === -2 ? external?.name : "V" + overlay} ·{" "}
                {aligned
                  ? "Cα RMSD " +
                    aligned.rmsd.toFixed(3) +
                    " Å (" +
                    aligned.count +
                    ")"
                  : "无法叠合 · 需要至少 3 个同编号 Cα"}
                <button onClick={() => setOverlay(-1)}>
                  <X size={15} />
                </button>
              </div>
            )}
            <div className="legend">
              {style !== "ball-and-stick" && (
                <>
                  <span>α 螺旋</span>
                  <span>β 折叠</span>
                  <span>环区</span>
                </>
              )}
              <span>选区</span>
            </div>
            <div className="hint">
              {hovered ? (
                <>
                  <MousePointer2 size={13} />
                  {model.residues.get(hovered.res)?.name} {hovered.id}
                </>
              ) : (
                <>
                  {styles[style]}
                  <em />
                  拖动旋转 · 滚轮缩放
                </>
              )}
            </div>
          </div>
          <div className="sequence">
            <div className="line">
              <h3>
                序列{" "}
                <small>
                  {title}
                  {model.chains.length} 链 · {model.residues.size} 残基 ·{" "}
                  {model.atoms.size} 原子
                </small>
              </h3>
              <span>V{index}</span>
            </div>
            <div className="rail">
              {model.chains.map((chain) => (
                <div className="chain" key={chain}>
                  <button
                    disabled={busy}
                    onClick={() =>
                      select(
                        [...model.residues.values()]
                          .filter((r) => r.chain === chain)
                          .map((r) => r.id),
                      )
                    }
                  >
                    {chain || "∅"}
                  </button>
                  {[...model.residues.values()]
                    .filter((r) => r.chain === chain)
                    .map((r, i) => (
                      <button
                        key={r.id}
                        disabled={busy}
                        title={r.name + " " + r.id}
                        className={
                          selected.has(r.id)
                            ? "selected"
                            : hovered?.res === r.id
                              ? "hot"
                              : ""
                        }
                        onClick={(e) => pick(r.id, e.shiftKey, true)}
                      >
                        {(i === 0 || i % 5 === 4) && <small>{r.num}</small>}
                        {amino[r.name] || "·"}
                      </button>
                    ))}
                </div>
              ))}
            </div>
          </div>
        </div>
        <aside>
          <nav>
            {tabs.map((t, i) => {
              const Icon = [SlidersHorizontal, ChartSpline, History][i];
              return (
                <button
                  key={t}
                  className={tab === i ? "chosen" : ""}
                  onClick={() => setTab(i)}
                >
                  <Icon size={16} />
                  {t}
                </button>
              );
            })}
          </nav>
          {tab === 0 && (
            <Editor
              {...{ model, ids, select, change, run, caps, pending, busy }}
              s={settings}
              focus={() => view?.focus(ids)}
              cancel={() => pending && core?.cancel(pending.id).catch(report)}
            />
          )}
          {tab === 1 && (
            <Analysis
              revision={revision}
              prior={history[index - 1]?.model}
              ids={ids}
              select={(x) => {
                if (!busy) select(x);
              }}
              download={downloadArtifact}
            />
          )}
          {tab === 2 && (
            <section className="scroll">
              <h3>
                编辑历史 <small>当前会话</small>
              </h3>
              <p>点击版本回到该步。回退后执行新操作将替换后续记录。</p>
              {history.map((h, i) => (
                <div className="history" key={i}>
                  <button
                    disabled={busy}
                    className={i === index ? "current" : ""}
                    onClick={() => jump(i)}
                  >
                    V{i}　{h.label}
                  </button>
                  {i !== index && (
                    <button title="叠合此版本" onClick={() => setOverlay(i)}>
                      <Layers2 size={17} />
                    </button>
                  )}
                </div>
              ))}
            </section>
          )}
          {busy && tab !== 0 && (
            <button className="progress" onClick={() => setTab(0)}>
              查看计算进度 <ArrowUpRight size={15} />
            </button>
          )}
        </aside>
      </div>
      {["connect", "help"].includes(menu) && (
        <div className="veil" onClick={() => setMenu("")}>
          <div
            className="dialog"
            role="dialog"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="line">
              <h2>{menu === "connect" ? "MolBridge Core" : "操作帮助"}</h2>
              <button onClick={() => setMenu("")}>
                <X size={18} />
              </button>
            </div>
            {menu === "connect" ? (
              core ? (
                <>
                  <p>
                    同源服务 · v{caps?.version}　 TMOL {caps?.tmol_device} /
                    OpenMM {caps?.platform}
                  </p>
                  <p>{caps?.operations.join(" · ")}</p>
                  <button
                    className="primary"
                    onClick={() => {
                      setCaps(undefined);
                      setCore(undefined);
                      setMenu("");
                    }}
                  >
                    断开连接
                  </button>
                </>
              ) : (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    connect(String(new FormData(e.currentTarget).get("token")));
                  }}
                >
                  <p>
                    请输入私有服务器的
                    MOLBRIDGE_TOKEN。令牌仅保存在页面内存。连接后点击运行，将当前结构发送至同源
                    Core。
                  </p>
                  <input
                    type="password"
                    placeholder="Bearer Token"
                    name="token"
                    autoComplete="off"
                    required
                    autoFocus
                  />
                  <button className="primary" disabled={linking}>
                    <Server size={16} />
                    连接服务器
                  </button>
                </form>
              )
            ) : (
              <>
                <p>
                  左键拖动旋转，右键拖动平移，滚轮缩放。点选模型或序列，Shift 或
                  + 切换多选。原子模式自动累加，按点选顺序测量。
                </p>
                <p>
                  邻域以点中的原子为中心，选取球内有原子的整残基。序列始终按残基选择。计算范围以建模面板为准。
                </p>
                <p>
                  叠合使用同链、同编号和插入码的标准氨基酸
                  Cα，仅变换参考显示。粉色代表参考。仅限已知对应的结构。
                </p>
                <p>
                  刷新将清空本地记录。请及时导出。单模型 PDB
                  需先处理交替构象，非标准残基与配体请先确认参数。
                </p>
              </>
            )}
          </div>
        </div>
      )}
      {error && (
        <div role="alert">
          {error}
          <button onClick={() => fail("")}>
            <X size={16} />
          </button>
        </div>
      )}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
