import assert from "node:assert/strict";
import { watchMD } from "../examples/viewer.mjs";

const id = "f".repeat(32);
const updates = ["running", "running", "running", "succeeded"];
const previews = [null, "first", "first", "last"];
globalThis.fetch = async (url, options) => {
  assert.equal(options.mode, "same-origin");
  assert.ok(url.startsWith("/molbridge/v1/jobs/" + id));
  if (url.endsWith(".pdb")) {
    const text = previews.shift();
    return new Response(text, { status: text ? 200 : 404 });
  }
  return Response.json({status: updates.shift(), progress: {stage: "dynamics"}});
};
const seen = [];
await watchMD(id, pdb => seen.push(pdb));
assert.deepEqual(seen, ["first", "last"]);
await assert.rejects(watchMD("../bad", () => {}), /Invalid/);
