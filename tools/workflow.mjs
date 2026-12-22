// Integration test: runs the real Fold suite and saves reports on the target server.
// For an isolated server, set PROOFRUN_URL=http://127.0.0.1:<port>.
import { chromium } from "playwright";
import assert from "node:assert/strict";
const url = new URL(
  "/fold.html",
  process.env.PROOFRUN_URL || "http://127.0.0.1:4598",
);
assert.ok(["localhost", "127.0.0.1"].includes(url.hostname));
const browser = await chromium.launch();
try {
  const p = await browser.newPage({ locale: "ko-KR" });
  const errors = [];
  p.on("pageerror", (err) => errors.push(err.message));
  const $ = (s) => p.locator(s);
  const run = async (button) => {
    const response = p.waitForResponse(
      (r) => r.url() === url.origin + "/api/run",
      { timeout: 90000 },
    );
    await $(button).click();
    const r = await response;
    const data = await r.json();
    assert.ok(r.ok(), data.detail);
    await $(".subtitle")
      .filter({ hasText: new RegExp("#" + data.id + "$") })
      .waitFor();
    await $(".demo-title .flag." + data.verdict).waitFor();
    assert.equal(await $("#scenario").inputValue(), data.scenario);
    return data;
  };
  await p.goto(url.href);
  await $("#run").waitFor();
  if (await $(".empty").isVisible()) {
    assert.match(await $("#run").innerText(), /첫 검증/);
    await run("#run");
  }
  const initial = await $("#scenario").inputValue();
  await $('[data-metric="liveMs"]').click();
  await $("#fault").click();
  const fault = await run("#go");
  assert.equal(fault.mode, "negative");
  assert.equal(fault.verdict, "block");
  assert.equal(fault.scenario, initial);
  const board = fault.checks.find((c) => c.id === "board");
  assert.ok(board.rendered >= board.limit && board.failedCount > 0);
  assert.ok((await $(".brief").innerText()).includes(board.rendered + "개"));
  const clean = await run("#run");
  assert.equal(clean.mode, "standard");
  assert.notEqual(clean.verdict, "block");
  assert.equal(clean.control.id, fault.id);
  await $("#control").click();
  await $("#readControl").click();
  await $("#current").waitFor();
  assert.equal(await $("#toast").isVisible(), false);
  assert.ok(await $(".demo-title .flag.block").isVisible());
  await $("#current").click();
  await $("#current").waitFor({ state: "hidden" });
  assert.match(
    await $(".subtitle").innerText(),
    new RegExp("#" + clean.id + "$"),
  );
  assert.equal(
    await $("[data-metric=liveMs]").getAttribute("aria-pressed"),
    "true",
  );
  assert.deepEqual(errors, []);
  console.log(
    "Fold: fault detected, normal run recovered, past and current reports matched.",
  );
} finally {
  await browser.close();
}
