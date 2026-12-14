// Browser-side API for an authenticated, same-origin application proxy.
// Keep service credentials on the proxy and authorize each job there.
const base = "/molbridge/v1/";

async function request(path, options) {
  const response = await fetch(base + path, {
    ...options, mode: "same-origin", cache: "no-store", redirect: "error",
  });
  if (!response.ok) throw new Error(`MolBridge HTTP ${response.status}`);
  return response;
}

export async function measureGeometry(query, signal) {
  const response = await request("geometry", {
    signal, method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(query),
  });
  return response.json();
}

export async function editStructure(task, {
  signal, onUpdate, key = crypto.randomUUID(),
} = {}) {
  const response = await request("jobs", {
    signal, method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": key },
    body: JSON.stringify(task),
  });
  let job = await response.json();
  if (!/^[a-f0-9]{32}$/.test(job.id)) throw new Error("Invalid job ID");
  const path = "jobs/" + job.id;
  onUpdate?.(job);
  while (["queued", "running"].includes(job.status)) {
    job = await (await request(path + "?wait_s=10", { signal })).json();
    onUpdate?.(job);
  }
  if (job.status !== "succeeded" || !job.artifacts["final.pdb"])
    throw new Error(job.error || "No final structure");
  const bytes = await (await request(path + "/artifacts/final.pdb", { signal })).arrayBuffer();
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const hex = Array.from(digest, b => b.toString(16).padStart(2, "0")).join("");
  if (hex !== job.artifacts["final.pdb"].sha256) throw new Error("PDB checksum mismatch");
  return { pdb: new TextDecoder().decode(bytes), reference: { job_id: job.id }, job };
}

// Load a new revision without deleting the caller's existing model.
export async function loadRevision(plugin, revision) {
  const source = await plugin.builders.data.rawData({
    data: revision.pdb, label: "MolBridge " + revision.job.id.slice(0, 8),
  });
  const trajectory = await plugin.builders.structure.parseTrajectory(source, "pdb");
  await plugin.builders.structure.hierarchy.applyPreset(trajectory, "default");
  return source.ref;
}
