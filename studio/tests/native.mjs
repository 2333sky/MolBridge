import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
  args: ["--enable-unsafe-swiftshader"],
});
const page = await browser.newPage({
  deviceScaleFactor: Number(process.env.DPR || 0.65),
  viewport: { width: 1280, height: 800 },
});
let submissions = 0;
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("request", (r) => {
  if (r.url().endsWith("/v1/jobs") && r.method() === "POST") submissions++;
});
page.setDefaultTimeout(60000);
page.on("console", (msg) => {
  if (msg.type() === "error") console.log(msg.text().slice(0, 200));
});
await page.goto(
  (process.env.MOLBRIDGE_URL || "http://127.0.0.1:8787") + "/studio/",
);
await page.waitForSelector(".msp-drag-drop-overlay", { state: "attached" });

const file = process.argv[2] || "../tests/data/1UBQ.pdb";
await page.evaluate(
  ({ name, data }) => {
    const dt = new DataTransfer();
    dt.items.add(new File([data], name));
    document.querySelector(".msp-drag-drop-overlay").dispatchEvent(
      new DragEvent("drop", {
        dataTransfer: dt,
        bubbles: true,
        cancelable: true,
      }),
    );
  },
  { name: file.split("/").pop(), data: readFileSync(file, "utf8") },
);
await page.getByLabel("局部残基").waitFor();
console.log((await page.locator(".tm").innerText()).slice(0, 110));
await page.locator("input[name=token]").fill(process.env.MOLBRIDGE_TOKEN);
await page.getByText("连接", { exact: true }).click();
await page.waitForSelector(".tm .run:enabled", { timeout: 10000 });
const box = await page.locator("canvas").first().boundingBox();
assert(box);
await page.mouse.move(box.x + 30, box.y + 30);
await page.mouse.down({ button: "right" });
await page.mouse.move(box.x + 60, box.y + 40, { steps: 4 });
await page.mouse.up({ button: "right" });
assert.equal(await page.locator(".wheel").count(), 0);
await page.mouse.click(box.x + 10, box.y + 10, { button: "right" });
assert.equal(await page.locator(".wheel").count(), 0);
for (const dx of [0, 40, -50, 80, -100, 110, -140]) {
  await page.mouse.click(box.x + box.width / 2 + dx, box.y + box.height / 2, {
    button: "right",
  });
  await page.waitForTimeout(250);
  if (await page.locator(".wheel").count()) break;
}
assert.equal(await page.locator(".wheel").count(), 1);
assert.equal(submissions, 0);
for (const action of ["Score", "Repack", "Minimize", "Mutate"]) {
  await page.locator(".wheel").getByText(action, { exact: true }).click();
  assert.match(
    await page.locator(".popup strong").innerText(),
    new RegExp(action),
  );
  const card = await page.locator(".popup form").boundingBox();
  assert(
    card.x >= box.x &&
      card.y >= box.y &&
      card.x + card.width <= box.x + box.width &&
      card.y + card.height <= box.y + box.height,
  );
}
await page.keyboard.press("Escape");
await page.locator(".wheel").waitFor({ state: "hidden" });
await page.getByLabel("局部残基").selectOption("A:6");
await page.locator(".wheel").getByText("Mutate").click({ timeout: 5000 });
await page.locator(".popup select").selectOption("SER");
assert.equal(submissions, 0);
await page.locator(".popup .run").click();
await page.waitForSelector('.tm [role=alert], .tm summary:text("Jobs")', {
  timeout: 90000,
});
console.log((await page.locator(".tm").innerText()).slice(-400));
assert.equal(await page.locator(".tm [role=alert]").count(), 0);
assert.equal(submissions, 1);
const residue = page.locator('[aria-label="局部残基"] option[value="A:6"]');
assert.match(await residue.innerText(), /SER/);
await page.getByText("↶ Undo").click();
assert.match(await residue.innerText(), /LYS/);
await page.getByText("Redo v2").click();
assert.match(await residue.innerText(), /SER/);
await page.locator(".tm .run").click();
await page.getByText("逐残基评分").click();
await page.getByText("应用评分着色").click();
await page.waitForTimeout(1000);
await page.getByText("恢复配色").click();
await page.waitForTimeout(800);
assert.equal(await page.locator(".tm [role=alert]").count(), 0);
assert.equal(await page.locator('[aria-label="结构版本"] option').count(), 2);
assert.equal(submissions, 2);
assert.deepEqual(errors, []);
await browser.close();
