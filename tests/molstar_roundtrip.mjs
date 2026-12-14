// Run against a live service, using the Node process as a trusted test proxy.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { editStructure, measureGeometry } from "../examples/molstar.mjs";

const require = createRequire(import.meta.url);
const { parsePDB } = require("molstar/lib/commonjs/mol-io/reader/pdb/parser.js");
const { trajectoryFromPDB } = require("molstar/lib/commonjs/mol-model-formats/structure/pdb.js");
const http = globalThis.fetch;
globalThis.fetch = (path, init) => {
  assert.ok(path.startsWith("/molbridge/v1/"));
  const headers = new Headers(init.headers);
  headers.set("Authorization", "Bearer " + process.env.MOLBRIDGE_TOKEN);
  const url = process.env.MOLBRIDGE_URL || "http://127.0.0.1:8787";
  return http(url + path.slice("/molbridge".length), { ...init, headers });
};
const atoms = ["A:6:N", "A:6:CA", "A:6:CB", "A:6:CG"];
const revision = await editStructure({
  operation: "openmm.edit", pdb: await readFile("tests/data/1UBQ.pdb", "utf8"),
  moves: [{ kind: "torsion", atoms, degrees: 60 }],
});
const geometry = await measureGeometry({ pdb: revision.reference, measurements: [atoms] });
assert.ok(Math.abs(geometry.measurements[0].value - 60) < 0.1);
const parsed = await parsePDB(revision.pdb, "test").run();
assert.ok(!parsed.isError);
const trajectory = await trajectoryFromPDB(parsed.result).run();
const count = trajectory.representative.atomicHierarchy.atoms._rowCount;
assert.equal(count, 602);
console.log("Mol* atoms", count, geometry.measurements[0]);
