import { useMemo } from "react";
import { contacts, measure, type Model } from "./model";
import type { Revision } from "./core";

function differences(model: Model, before: Model | undefined, ids: string[]) {
  const now = contacts(model, ids);
  const old = before
    ? contacts(before, ids)
    : new Map<string, { from: string; to: string; d: number }>();
  return [...new Set([...now.keys(), ...old.keys()])]
    .map((k) => ({ k, old: old.get(k), now: now.get(k) }))
    .sort((a, b) => (a.now?.d ?? Infinity) - (b.now?.d ?? Infinity));
}
const fmt = (n?: number) => n?.toFixed(2) ?? "—";
export function Analysis({
  revision,
  prior,
  ids,
  select,
  download,
}: {
  revision: Revision;
  prior?: Model;
  ids: string[];
  select: (ids: string[]) => void;
  download: (name: string) => void;
}) {
  const { model, job, pairs } = revision;
  const s = job?.summary;
  const rows = useMemo(
    () => differences(model, prior, ids),
    [model, prior, ids],
  );
  const terms = s?.weighted_terms ?? s?.components_kj_mol;
  const a = s?.initial_score ?? s?.initial_kj_mol,
    b = s?.score ?? s?.potential_kj_mol;
  const geom = measure(model, ids),
    previous = prior && measure(prior, ids);
  const unit = ids.length === 2 ? "Å" : "°";
  return (
    <div className="scroll analysis">
      {s && job && (
        <section>
          <h3>
            {revision.label}
            <small>{s.engine_wall_s.toFixed(2)} s</small>
          </h3>
          {b !== undefined && (
            <>
              <div className="score">
                <span>
                  {s.score !== undefined ? "β2016 · 评分单位" : "势能 · kJ/mol"}
                </span>
                <strong>
                  {a !== undefined && fmt(a) + " → "}
                  {fmt(b)}
                </strong>
              </div>
              {s.score !== undefined && (
                <p>评分用于模型诊断，不能解释为突变自由能或活性。</p>
              )}
            </>
          )}
          {s.interaction && (
            <div className="line">
              组间评分 · {s.interaction.residue_pairs} 对
              <b>{fmt(s.interaction.score)}</b>
            </div>
          )}
          {s.packed_residues && (
            <button className="link" onClick={() => select(s.packed_residues!)}>
              选中实际允许重排的 {s.packed_residues.length} 个残基
            </button>
          )}
          {s.residual_forces && (
            <p
              className={
                s.residual_forces.rms_within_tolerance === false
                  ? "warning"
                  : ""
              }
            >
              可移动原子残余力 RMS 分量{" "}
              {fmt(Number(s.residual_forces.rms_component_kj_mol_nm))} kJ/mol/nm
              {s.residual_forces.rms_within_tolerance === false
                ? " · 未达到设定容差 " + job.options.tolerance_kj_mol_nm
                : ""}
            </p>
          )}
          {terms && (
            <details>
              <summary>能量分项</summary>
              <div className="line muted">
                <span>分项</span>
                <span>{s.initial_weighted_terms ? "初始 → 最终" : "数值"}</span>
              </div>
              {Object.entries(terms).map(([k, v]) => (
                <div className="line data" key={k}>
                  {k}
                  <b>
                    {s.initial_weighted_terms &&
                      fmt(s.initial_weighted_terms[k]) + " → "}
                    {fmt(v)}
                  </b>
                </div>
              ))}
            </details>
          )}
          {pairs?.length ? (
            <details>
              <summary>残基对评分 · 按绝对值排序</summary>
              {pairs.map((r) => (
                <button
                  key={r.i + r.j}
                  className="line data"
                  onClick={() => select([r.i, r.j])}
                >
                  {r.i} / {r.j}
                  <b>{fmt(+r.score)}</b>
                </button>
              ))}
            </details>
          ) : null}
          <details>
            <summary>任务参数与产物</summary>
            <p>
              {job.id} · {job.engine_version}
            </p>
            <p>提交选区 · {revision.selection.join(", ") || "空"}</p>
            <pre>{JSON.stringify(job.options, null, 2)}</pre>
            {Object.keys(job.artifacts).map((n) => (
              <button key={n} className="link" onClick={() => download(n)}>
                ↓ {n}
              </button>
            ))}
          </details>
        </section>
      )}
      <section>
        <h3>几何测量</h3>
        {geom === undefined ? (
          <p>
            选择原子模式，依次点选 2、3 或 4
            个原子测量距离、夹角或有符号二面角。
          </p>
        ) : (
          <>
            <p>{ids.join(" → ")}</p>
            <div className="line">
              {["", "", "距离", "夹角", "二面角"][ids.length]}
              <b>
                {previous !== undefined && fmt(previous) + " → "}
                {fmt(geom)} {unit}
              </b>
            </div>
          </>
        )}
      </section>
      <section>
        <h3>
          邻近接触 <small>≤ 4.5 Å</small>
        </h3>
        <p>
          按整残基比较最近重原子距离，含共价连接。
          {prior ? "左为上一步，右为当前。“—” 表示超出阈值或缺失。" : ""}
        </p>
        {rows.map((r) => (
          <button
            key={r.k}
            disabled={!r.now}
            className="line data"
            onClick={() => r.now && select([r.now.from, r.now.to])}
          >
            <span>
              {r.old &&
                r.now &&
                (r.old.from !== r.now.from || r.old.to !== r.now.to) && (
                  <>
                    <small>
                      {r.old.from} ↔ {r.old.to}
                    </small>
                    <br />
                  </>
                )}
              {(r.now ?? r.old)!.from} ↔ {(r.now ?? r.old)!.to}
            </span>
            <b>
              {prior && fmt(r.old?.d) + " → "}
              {fmt(r.now?.d)}
            </b>
          </button>
        ))}
        {!rows.length && <p>当前选区无外部接触</p>}
      </section>
    </div>
  );
}
