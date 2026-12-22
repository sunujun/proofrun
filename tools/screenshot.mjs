// Export only the app viewport, with no accounts, local paths or browser chrome.
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
const base = new URL("/", process.env.PROOFRUN_URL || "http://127.0.0.1:4598")
  .href;
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const output = process.env.PROOFRUN_SCREENSHOTS || "artifacts";
await mkdir(output, { recursive: true });
const browser = await chromium.launch();
try {
  for (const [w, h] of [
    [1440, 940],
    [390, 844],
    [320, 720],
    [1100, 800],
  ]) {
    const p = await browser.newPage({
      viewport: { width: w, height: h },
      deviceScaleFactor: 1,
      reducedMotion: "reduce",
    });
    const errors = [];
    p.on("pageerror", (err) => errors.push(String(err)));
    const requests = [];
    p.on("request", (r) => requests.push(r.url()));
    await p.goto(base + "fold.html");
    await p.waitForSelector("#run", { timeout: 6000 });
    await p.evaluate(() => document.fonts.ready);
    const report = await p.locator("main").innerText();
    const empty = await p.locator(".empty").isVisible();
    if (empty) assert.match(report, /첫 검증/);
    else {
      assert.match(await p.locator(".testTotal").innerText(), /\d+\s*\/\s*\d+/);
      assert.equal(await p.locator(".stat").count(), 3);
    }
    assert.ok(
      !/(github|https?:|\/Users\/|\/home\/|localhost:|127\.0\.|아이디|@)/i.test(
        report,
      ),
    );
    assert.ok(requests.every((u) => u.startsWith(base)));
    let overflow = await p.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    console.log(w, overflow, await p.locator("main").boundingBox());
    assert.ok(overflow <= 1);

    await p.screenshot({
      path:
        w === 1440
          ? output + "/Proofrun.png"
          : output + "/mobile-" + w + ".png",
      fullPage: true,
    });
    for (const id of [
      "rules",
      "explain",
      "raw",
      "history",
      "fault",
      "control",
    ]) {
      if (
        (empty && !["rules", "history"].includes(id)) ||
        (id === "control" && !(await p.locator("#control").count()))
      )
        continue;
      await p.locator("#" + id).click();
      await p.waitForSelector("dialog[open]");
      await p.locator("#close").click();
    }
    if (!empty) {
      await p.locator("[data-metric=scriptBytes]").click();
      assert.ok(
        (await p.locator(".plot").getAttribute("aria-label")).includes("kB"),
      );
    }
    assert.deepEqual(errors, []);
    await p.close();
  }
} finally {
  await browser.close();
}
