import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  parse,
  measure,
  contacts,
  neighborhood,
  scope,
  toggle,
  fit,
} from "../src/model";
import { initial, protocol } from "../src/protocols";
const pdb = readFileSync("../tests/data/1UBQ.pdb", "utf8");
const model = parse(pdb);
test("author IDs, blank chains, insertion codes and ambiguous records", () => {
  const first = pdb.split("\n")[0];
  assert.equal(
    parse(first.slice(0, 21) + "    1A" + first.slice(27)).atoms.get(":1A:N")!
      .name,
    "N",
  );
  assert.throws(() => parse(first + "\n" + first));
  assert.throws(() => parse("MODEL        1\n" + first));
  assert.throws(() => parse(first.slice(0, 16) + "B" + first.slice(17)));
});
test("neighborhood is spatial, selection is ordered, contacts skip hydrogens", () => {
  assert.deepEqual(neighborhood(model, "A:6:CA", 0.5), ["A:6"]);
  assert.ok(neighborhood(model, "A:6:CA", 6).includes("A:5"));
  assert.ok(contacts(model, ["A:6"]).get("A:7")!.d < 1.5);
  assert.deepEqual(scope(["A:6:N", "A:6:CA", "A:7"]), ["A:6", "A:7"]);
  assert.deepEqual(toggle(["A:6", "A:7"], ["A:6"], true), ["A:7"]);
});
test("signed torsion agrees with Core, missing atoms stay undefined", () => {
  const ids = ["N", "CA", "CB", "CG"].map((a) => "A:6:" + a);
  assert.equal(measure(model, ["A:6:N", "A:6:UNKNOWN"]), undefined);
  assert.ok(Math.abs(measure(model, ids)! - -175.56118476034544) < 0.0001);
});
test("rigid fit of reordered translated and rotated Cα positions", () => {
  const moved = parse(pdb);
  for (const { xyz: p } of moved.atoms.values()) {
    const [x, y, z] = p;
    p[0] = 5 - y;
    p[1] = x + 7;
    p[2] = z - 5;
  }
  moved.atoms = new Map([...moved.atoms].reverse());
  const result = fit(model, moved)!;
  assert.equal(result.count, 76);
  assert.ok(result.rmsd < 1e-5);
});
test("local edits never silently become global tasks", () => {
  assert.throws(() => protocol(model, [], { ...initial, action: "Minimize" }));
  assert.throws(() => protocol(model, [], initial));
  const ids = ["A:6:CA", "A:6:CB"];
  assert.deepEqual(protocol(model, ids, initial).replacements, [
    { expected: "LYS", identity: "SER", residue: "A:6" },
  ]);
  assert.deepEqual(
    protocol(model, ids, { ...initial, action: "Minimize", engine: "OpenMM" })
      .movable_residues,
    ["A:6"],
  );
  assert.ok(
    !(
      "movable_residues" in
      protocol(model, ids, { ...initial, action: "Relax" })
    ),
  );
  assert.equal(
    protocol(model, [], { ...initial, action: "Score" }).interaction,
    undefined,
  );
});
