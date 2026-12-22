// Uses sample reports. The app cannot change the registry during this check.
import { base, mockWorkspace } from "./ui-fixtures.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
await mkdir("artifacts", { recursive: true });
const browser = await chromium.launch();
const errors = [];
try {
  for (const touch of [false, true]) {
    const p = await browser.newPage({
      serviceWorkers: "block",
      locale: "ko-KR",
      reducedMotion: "reduce",
      hasTouch: touch,
      viewport: { width: touch ? 375 : 821, height: 975 },
    });
    p.setDefaultTimeout(4500);
    p.on("pageerror", (e) => errors.push(e.message));
    await mockWorkspace(p, errors);
    const $ = (s) => p.locator(s);
    const button = async (s) => (touch ? $(s).tap() : $(s).click());
    const ready = async () => {
      await $("#bars button").first().waitFor();
      await p.evaluate(() => document.fonts.ready);
    };
    const shot = (name) =>
      p.screenshot({
        path: "artifacts/" + name + ".png",
        animations: "disabled",
      });
    const fits = async () =>
      assert.ok(
        await p.evaluate(
          () =>
            document.documentElement.scrollWidth <= innerWidth &&
            [...document.querySelectorAll("dialog[open]")].every(
              (d) => d.scrollWidth <= d.clientWidth + 1,
            ),
        ),
      );
    await p.goto(base);
    await ready();
    const total = await $("#rows article").count();
    if (!touch) {
      await shot("studio-panel");
      await button("#theme");
      await p.reload();
      await ready();
      assert.equal(await $("html").getAttribute("data-appearance"), "day");
      await p.setViewportSize({ width: 1440, height: 940 });
      await shot("studio-light");
      await button("#theme");
      await button("#fileMode");
      const fileTimes = await $("#bars button").evaluateAll((els) =>
        els.map((b) => parseFloat(b.querySelector("i").style.height)),
      );
      assert.ok(
        fileTimes.every(
          (value, index) => !index || value <= fileTimes[index - 1],
        ),
      );
      await shot("studio-files");
      await $("#bars button").first().click();
      assert.equal(
        await p.evaluate(() => document.activeElement.tagName),
        "SUMMARY",
      );
      await button("#testMode");
      await $("#bars button").first().focus();
      await p.keyboard.press("ArrowRight");
      assert.ok(await $("#barTip").isVisible());
      await p.keyboard.press("Enter");
      assert.equal(await p.evaluate(() => document.activeElement.id), "case-1");
      await $("#sort").selectOption("time");
      const durations = await $("#rows summary time").allTextContents();
      const millis = durations.map(
        (s) => parseFloat(s) * (s.endsWith(" s") ? 1000 : 1),
      );
      assert.ok(
        millis.every((value, index) => !index || value <= millis[index - 1]),
      );
      await $("#sort").selectOption("name");
      assert.equal(await $("#rows article").count(), total);
      await button("#compare");
      await p.getByText("추가된 테스트", { exact: true }).waitFor();
      await button("[data-tab=tests]");
      await button("#slowest");
      assert.ok(
        await p.evaluate(() => document.activeElement.matches("#rows article")),
      );
      await p.setViewportSize({ width: 1024, height: 768 });
      await p.evaluate(
        () => (document.documentElement.style.fontSize = "20px"),
      );
      await fits();
    } else {
      await shot("studio-touch");
      const seen = [];
      let idx = 0;
      do {
        seen.push(
          ...(await $("#bars button").evaluateAll((els) =>
            els.map((b) => Number(b.dataset.test)),
          )),
        );
        if (await $("#nextPage").isDisabled()) break;
        await button("#nextPage");
      } while (++idx < 50);
      assert.deepEqual(
        seen,
        Array.from({ length: total }, (_, i) => i),
      );
      await $("#bars button").last().tap();
      assert.equal(
        await p.evaluate(() => document.activeElement.id),
        "case-" + (total - 1),
      );
      await button("#slowest");
      const peak = await $("#bars button.longest").getAttribute("data-test");
      assert.equal(
        await p.evaluate(() => document.activeElement.id),
        "case-" + peak,
      );
      await button("#fileMode");
      await fits();
      await p.setViewportSize({ width: 812, height: 375 });
      await fits();
      await button("#showNav");
      await button("#add");
      await fits();
      await p.setViewportSize({ width: 320, height: 640 });
      await fits();
      await button("#close");
    }
    await p.close();
  }
  assert.deepEqual(errors, []);
  console.log(
    "Themes, file totals, keyboard, jump, sort, baseline, touch paging, landscape and enlarged text: OK",
  );
} finally {
  await browser.close();
}
