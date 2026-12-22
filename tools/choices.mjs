// Run against sample reports. All non-GET requests are intercepted locally.
import { base, mockWorkspace } from "./ui-fixtures.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";

const errors = [];
await mkdir("artifacts", { recursive: true });
const browser = await chromium.launch();
try {
  for (const touch of [false, true]) {
    const p = await browser.newPage({
      serviceWorkers: "block",
      locale: "ko-KR",
      reducedMotion: "reduce",
      hasTouch: touch,
      viewport: touch
        ? { width: 320, height: 640 }
        : { width: 1440, height: 940 },
    });
    p.setDefaultTimeout(4500);
    p.on("pageerror", (err) => errors.push(err.message));
    await mockWorkspace(p, errors);
    const $ = (s) => p.locator(s);
    const hit = (node) => (touch ? node.tap() : node.click());
    const trigger = (id) =>
      $(".choice:has(select#" + id + ") button[role=combobox]");
    const menu = p.getByRole("listbox");
    const open = async (id, shot) => {
      await hit(trigger(id));
      await menu.waitFor();
      assert.equal(await trigger(id).getAttribute("aria-expanded"), "true", id);
      assert.equal(
        await menu.getByRole("option", { selected: true }).count(),
        1,
        id,
      );
      assert.ok(
        await menu.evaluate((el) => {
          const r = el.getBoundingClientRect();
          const mid = document.elementFromPoint(
            r.left + r.width / 2,
            r.top + r.height / 2,
          );
          return (
            r.left >= -1 &&
            r.right <= innerWidth + 1 &&
            r.top >= -1 &&
            r.bottom <= innerHeight + 1 &&
            el.contains(mid)
          );
        }),
        id + " clipped or covered at " + p.viewportSize().width,
      );
      if (shot)
        await p.screenshot({
          path: "artifacts/picker-" + shot + ".png",
          animations: "disabled",
        });
    };
    const closed = async (id) => {
      await menu.waitFor({ state: "hidden" });
      assert.equal(
        await trigger(id).getAttribute("aria-expanded"),
        "false",
        id,
      );
    };
    const pick = async (id, value) => {
      const idx = await $("#" + id).evaluate(
        (s, v) => [...s.options].findIndex((o) => o.value === v),
        value,
      );
      assert.ok(idx >= 0, id);
      await hit(menu.getByRole("option").nth(idx));
      await closed(id);
      assert.equal(await $("#" + id).inputValue(), value);
    };
    await p.goto(base);
    await $("#rows details").first().waitFor();
    await p.evaluate(() => document.fonts.ready);
    if (touch) await hit($("#theme"));

    await open("ref");
    await hit($("h1"));
    await closed("ref");
    await open("filter", touch ? "touch" : "filter");
    await pick("filter", "passed");
    assert.ok(await $("#rows article").count());
    if (touch) {
      await open("sort");
      await pick("sort", "time");
      await hit($("#showNav"));
    } else {
      await trigger("sort").press("Enter");
      await menu.waitFor();
      await p.keyboard.press("ArrowDown");
      await p.keyboard.press("Enter");
      await closed("sort");
      assert.equal(await $("#sort").inputValue(), "time");
      await open("sort");
      await p.keyboard.press("ArrowDown");
      await p.keyboard.press("Escape");
      await closed("sort");
      assert.equal(await $("#sort").inputValue(), "time");
      assert.ok(
        await trigger("sort").evaluate((el) => document.activeElement === el),
      );
    }

    await hit($("[data-tool=repeat]"));
    await open("loopRef");
    await p.keyboard.press("Escape");
    await closed("loopRef");
    assert.ok(await $("#modal").isVisible());
    await open("times", touch ? undefined : "repeat");
    await pick("times", "4");
    await hit($("#close"));
    if (!touch) {
      await hit($("#add"));
      await open("engine");
      await pick("engine", "pytest");
      await hit($("#close"));
      await hit($("[data-tool=perf]"));
      await open("direction");
      await pick("direction", "high");
      await hit($("#close"));
      await hit($("[data-tool=draft]"));
      await open("kind");
      await pick("kind", "agent");
      await p.waitForFunction(() =>
        document.querySelector("#markdown")?.value.includes("코딩 에이전트"),
      );
    }
    await p.close();
  }
  assert.deepEqual(errors, []);
  console.log(
    "Eight pickers, desktop keyboard and pointer, dialog Escape, 320px touch: OK",
  );
} finally {
  await browser.close();
}
