// Serve through an authenticated same-origin proxy. Keep the service token there.
// onFrame receives the solute PDB. Reuse or replace the previous viewer object.
export async function watchMD(jobId, onFrame, signal) {
  if (!/^[a-f0-9]{32}$/.test(jobId)) throw new Error("Invalid job ID");
  const base = "/molbridge/v1/jobs/" + jobId;
  const options = { signal, cache: "no-store", mode: "same-origin" };
  let last;
  for (;;) {
    const res = await fetch(base + "?wait_s=5", options);
    if (!res.ok) throw new Error("Status HTTP " + res.status);
    const job = await res.json();
    if (["failed", "cancelled"].includes(job.status))
      throw new Error(job.error || job.status);
    if (job.progress?.stage === "dynamics" || job.status === "succeeded") {
      const frame = await fetch(base + "/preview.pdb", options);
      if (frame.ok) {
        const pdb = await frame.text();
        if (pdb !== last) await onFrame(pdb, job);
        last = pdb;
      } else if (frame.status !== 404 || job.status === "succeeded") {
        throw new Error("Preview HTTP " + frame.status);
      }
    }
    if (job.status === "succeeded") return job;
  }
}
