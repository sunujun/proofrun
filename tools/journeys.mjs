// Read sample results, including a comparison with renamed tests, without
// running a project or changing its settings.
import { base, mockWorkspace } from "./ui-fixtures.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
const output = "artifacts/journeys";
await mkdir(output, { recursive: true });
const errors = [];
const browser = await chromium.launch();
try {
  for (const width of [375, 821, 1440, 320]) {
    const touch = width < 600;
    const height = touch ? 667 : 870;
    const p = await browser.newPage({
      serviceWorkers: "block",
      viewport: { width, height },
      locale: "ko-KR",
      hasTouch: touch,
      reducedMotion: "reduce",
    });
    p.setDefaultTimeout(4000);
    p.on("pageerror", (err) => errors.push(err.message));
    await mockWorkspace(p, errors);
    const $ = (s) => p.locator(s);
    const hit = (el) => (touch ? el.tap() : el.click());
    const choose = async (name) => {
      if (await $("#rail").evaluate((el) => el.inert)) await hit($("#showNav"));
      await hit($("[data-key]").filter({ hasText: name }));
      await $("h1").filter({ hasText: name }).waitFor();
    };
    const frame = () =>
      p.evaluate(
        () =>
          new Promise((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
          ),
      );
    const visible = async (el, min = 0) => {
      const box = await el.boundingBox();
      assert.ok(
        box &&
          box.y >= min - 1 &&
          box.y + box.height <= height + 1 &&
          box.x >= -1 &&
          box.x + box.width <= width + 1,
        JSON.stringify({ width, box, min, el: String(el) }),
      );
    };
    const shot = async (name) => {
      await frame();
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
      );
      await p.screenshot({
        path: output + "/" + name + "-" + width + ".png",
        animations: "disabled",
      });
    };
    await p.goto(base);
    await $("#rows").waitFor();
    await p.evaluate(() => document.fonts.ready);
    if (width === 821) await hit($("#theme"));
    await choose("결제 서비스");
    await hit($("#compare"));
    const changes = $(".diff-group");
    await changes.first().waitFor();
    assert.match(await changes.first().innerText(), /누락된 테스트/);
    assert.equal(await changes.first().locator(".diff-item").count(), 2);
    await visible(changes.first().locator(".diff-item").first());
    await shot("comparison");
    await hit($("[data-tab=history]"));
    assert.equal(await $(".history[aria-current=true]").count(), 1);
    await shot("history");
    const firstRun = await $("#runHistory").textContent();
    await p.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await hit($(".recent [data-jump]").last());
    await $("#latest").waitFor();
    await visible($("#latest"));
    await visible($("#runHistory"));
    assert.equal(await p.evaluate(() => document.activeElement.id), "work");
    await shot("previous");
    await hit($("#latest"));
    await $("#latest").waitFor({ state: "hidden" });
    assert.equal(await $("#runHistory").textContent(), firstRun);
    await choose("재고 관리");
    const query = $("#query");
    await query.fill("store");
    await $("#filter").selectOption("failed");
    await $("#rows .hint").waitFor();
    assert.match(await $("#matchCount").textContent(), /중 0개/);
    await visible(query, 45);
    await visible($("#clearTests"), 45);
    await visible($("#rows .hint"), 45);
    await shot("empty");
    await hit($("#bars button").first());
    await hit($("#toast button"));
    assert.equal(await query.inputValue(), "store");
    assert.equal(await $("#filter").inputValue(), "failed");
    await hit($("#clearTests"));
    assert.equal(await $("#filter").inputValue(), "");
    assert.equal(await query.inputValue(), "");
    assert.equal(await $("#rows article").count(), 137);
    await $("#bars button").last().focus();
    const end = await $("#bars button").last().getAttribute("data-test");
    await p.keyboard.press("ArrowRight");
    assert.equal(
      await p.evaluate(() => document.activeElement.dataset.test),
      String(Number(end) + 1),
    );
    await p.keyboard.press("ArrowLeft");
    assert.equal(
      await p.evaluate(() => document.activeElement.dataset.test),
      end,
    );
    await query.fill("e");
    await $("#rows article").last().scrollIntoViewIfNeeded();
    await $("#toSummary").waitFor();
    await visible($("#toSummary"));
    await shot("long");
    await p.keyboard.press("/");
    assert.equal(await query.inputValue(), "e");
    await visible(query, 45);
    await $("#rows article").last().scrollIntoViewIfNeeded();
    await hit($("[data-tab=tests]"));
    await visible(query, 45);
    await $("#rows article").last().scrollIntoViewIfNeeded();
    await hit($("#toSummary"));
    await visible($("#runHistory"));
    assert.equal(await p.evaluate(() => window.scrollY), 0);
    console.log(
      width,
      "comparison, history, empty result, restore, paging, sticky navigation: OK",
    );
    await p.close();
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
