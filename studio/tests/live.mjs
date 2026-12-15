// Run only against a disposable authenticated CPU service with Studio mounted.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const token = process.env.MOLBRIDGE_TOKEN;
assert.ok(token);
const base = process.env.MOLBRIDGE_URL || "http://127.0.0.1:8787";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
  args: ["--enable-unsafe-swiftshader"],
});
const page = await browser.newPage({
  deviceScaleFactor: 0.65,
  viewport: { width: 1440, height: 900 },
});
const errors = [];
page.on("pageerror", (e) => {
  console.error(e);
  errors.push(e);
});
page.setDefaultTimeout(90000);
const button = (name) => page.getByRole("button", { name, exact: true });
const click = (name) => button(name).click();
const ready = async () => {
  await page.locator(".loading").waitFor({ state: "hidden" });
  assert.equal(
    await page.locator("[role=alert]").count(),
    0,
    (await page.locator("[role=alert]").allTextContents()) + "",
  );
};
const jobs = [];
page.on("response", async (res) => {
  if (/jobs\/[a-f0-9]{32}\?wait_s=/.test(res.url()) && res.ok()) {
    const job = await res.json();
    if (job.status === "succeeded") jobs.push(job);
  }
});
async function run(action) {
  await click("建模");
  await click(action);
  await click("运行 " + action);
  await page
    .locator(".analysis,.editor [role=alert],main>[role=alert]")
    .first()
    .waitFor({ timeout: 600000 });
  await ready();
  const job = jobs.at(-1);
  assert(job);
  const s = job.summary;
  console.log(
    action,
    job.operation,
    job.id,
    job.parent_id,
    s.initial_score ?? s.initial_kj_mol,
    "→",
    s.score ?? s.potential_kj_mol,
    s.interaction?.score,
  );
  return job;
}
try {
  await page.goto(base + "/studio/?legacy");
  await page.locator("canvas").first().waitFor();
  await ready();
  await click("分析");
  await page.locator(".analysis button.data").first().click();
  await ready();
  assert.match(await page.locator(".analysis").innerText(), /1[.]29 Å/);
  await click("建模");
  assert.equal(await page.locator(".chips button").count(), 2);
  await page.getByTitle("LYS A:6", { exact: true }).click();
  await ready();
  await click("连接 Core");
  await page.getByPlaceholder("Bearer Token").fill(token);
  await click("连接服务器");
  await page.locator(".dialog").waitFor({ state: "hidden" });
  await page.waitForTimeout(800);
  // Click the front sheet, then use the sequence rail for a known editing site.
  await page.mouse.click(542, 420);
  await page.waitForFunction(
    () => !document.querySelector(".chips")?.textContent.includes("LYS 6"),
  );
  console.log("3D pick:", await page.locator(".chips").textContent());
  await page.getByTitle("LYS A:6", { exact: true }).click();
  await ready();
  const mutation = await run("Mutate");
  assert.equal(mutation.options.replacements[0].residue, "A:6");
  assert.equal(mutation.options.replacements[0].expected, "LYS");
  assert.equal(mutation.options.replacements[0].identity, "SER");
  await page.getByTitle("SER A:6", { exact: true }).waitFor();
  assert.match(await page.locator(".overlay").innerText(), /Cα RMSD/);
  if (process.env.STUDIO_SCREENSHOT)
    await page.screenshot({ path: process.env.STUDIO_SCREENSHOT });
  await page.getByTitle("撤销").click();
  await page.getByTitle("LYS A:6", { exact: true }).waitFor();
  await page.getByTitle("重做").click();
  await page.getByTitle("SER A:6", { exact: true }).waitFor();
  await ready();
  const repack = await run("Repack");
  assert.equal(repack.parent_id, mutation.id);
  const min = await run("Minimize");
  assert.equal(min.parent_id, repack.id);
  assert.deepEqual(min.options.movable_residues, ["A:6"]);
  const score = await run("Score");
  assert.equal(score.parent_id, min.id);
  assert.equal(score.summary.interaction.residue_pairs, 75);
  const relax = await run("Relax");
  assert.equal(relax.parent_id, min.id);
  await click("建模");
  await click("OpenMM");
  const om = await run("Minimize");
  assert.equal(om.parent_id, relax.id);
  assert(om.summary.potential_kj_mol < om.summary.initial_kj_mol);
  const dl = page.waitForEvent("download");
  await click("导出 PDB");
  assert.match(await readFile(await (await dl).path(), "utf8"), /SER A\s+6 /);
  assert.deepEqual(errors, []);
  console.log("Studio native round trip passed");
} catch (e) {
  console.log((await page.locator("body").innerText()).slice(-800));
  throw e;
} finally {
  await browser.close();
}
