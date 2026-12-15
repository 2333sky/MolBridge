import { parse, type Model } from "./model";
export type Capabilities = {
  version: string;
  operations: string[];
  platform: string;
  tmol_device: string;
};
export type Job = {
  id: string;
  operation: string;
  status: string;
  error?: string;
  progress?: { stage: string };
  options: Record<string, unknown>;
  parent_id: string | null;
  engine_version: string;
  artifacts: Record<string, { sha256: string; bytes: number }>;
  summary: {
    initial_score?: number;
    device?: string;
    changes?: unknown;
    score?: number;
    initial_kj_mol?: number;
    potential_kj_mol?: number;
    weighted_terms?: Record<string, number>;
    initial_weighted_terms?: Record<string, number>;
    components_kj_mol?: Record<string, number>;
    packed_residues?: string[];
    engine_wall_s: number;
    interaction?: { score: number; residue_pairs: number };
    residual_forces?: Record<string, unknown>;
  };
};
export type Revision = {
  model: Model;
  label: string;
  job?: Job;
  source?: string;
  pairs?: { i: string; j: string; score: string }[];
  selection: string[];
};
export type Task = { operation: string; [key: string]: unknown };
export class Core {
  constructor(private token: string) {}
  async request(path: string, method = "GET", body?: unknown, key?: string) {
    const response = await fetch("/v1/" + path, {
      method,
      redirect: "error",
      mode: "same-origin",
      cache: "no-store",
      headers: {
        Authorization: "Bearer " + this.token,
        ...(body ? { "Content-Type": "application/json" } : {}),
        ...(key ? { "Idempotency-Key": key } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!response.ok) {
      const detail = (await response.json().catch(() => ({}))).detail;
      throw Error(
        response.status === 401
          ? "令牌无效，请重新连接"
          : Array.isArray(detail)
            ? detail.map((e) => e.loc.join(".") + " " + e.msg).join(" · ")
            : detail || "HTTP " + response.status,
      );
    }
    return response;
  }
  async capabilities(): Promise<Capabilities> {
    return (await this.request("capabilities")).json();
  }
  async cancel(id: string) {
    await this.request("jobs/" + id, "DELETE");
  }
  async artifact(job: Job, name: string) {
    const bytes = await (
      await this.request(
        "jobs/" + job.id + "/artifacts/" + encodeURIComponent(name),
      )
    ).arrayBuffer();
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    if (
      [...new Uint8Array(digest)]
        .map((n) => n.toString(16).padStart(2, "0"))
        .join("") !== job.artifacts[name].sha256
    )
      throw Error("产物 SHA-256 校验失败");
    return bytes;
  }
  async execute(
    input: { pdb: unknown; format?: string },
    task: Task,
    update: (job: Job) => void,
  ) {
    if (!crypto.subtle) throw Error("请通过 HTTPS 或 localhost 使用计算功能");
    const audit = await (await this.request("inspect", "POST", input)).json();
    if (
      task.operation.startsWith("tmol.") &&
      (audit.suspect_peptide_bonds.length ||
        Object.keys(audit.missing_backbone).length)
    )
      throw Error("预检发现主链缺失或肽键距离异常，请先检查链边界和断点");
    const key = crypto.randomUUID();
    const retry = async (request: () => Promise<Response>) => {
      try {
        return await request();
      } catch (error) {
        if (!(error instanceof TypeError)) throw error;
        await new Promise((resolve) => setTimeout(resolve, 600));
        return request();
      }
    };
    let job: Job = await (
      await retry(() =>
        this.request("jobs", "POST", { ...task, ...input }, key),
      )
    ).json();
    if (!/^[a-f0-9]{32}$/.test(job.id)) throw Error("任务 ID 无效");
    const path = "jobs/" + job.id;
    while (["queued", "running"].includes(job.status)) {
      update(job);
      job = await (await retry(() => this.request(path + "?wait_s=2"))).json();
    }
    if (job.status !== "succeeded")
      throw Error(
        job.error || (job.status === "cancelled" ? "计算已取消" : "计算失败"),
      );
    return job;
  }
  async run(current: Revision, task: Task, update: (job: Job) => void) {
    const pdb = current.source ? { job_id: current.source } : current.model.pdb;
    const job = await this.execute({ pdb }, task, update);
    const path = "jobs/" + job.id;
    const readOnly = ["tmol.score", "openmm.energy"].includes(job.operation);
    // A score may add hydrogens or rebuild residues. Preserve the exact submitted
    // coordinates (and parent reference) for subsequent edits.
    const model = readOnly
      ? current.model
      : parse(new TextDecoder().decode(await this.artifact(job, "final.pdb")));
    const pairs = job.artifacts["pairs.csv"]
      ? (await (await this.request(path + "/tables/pairs?limit=100")).json())
          .rows
      : undefined;
    return { model, job, source: readOnly ? current.source : job.id, pairs };
  }
}
