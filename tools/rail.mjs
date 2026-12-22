// Exercise the sidebar against sample reports; no registry or history writes.
import { origin, mockWorkspace } from "./ui-fixtures.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const errors = [];
const browser = await chromium.launch();
try {
  for (const reduced of [false, true]) {
    const page = await browser.newPage({
      serviceWorkers: "block",
      locale: "ko-KR",
      viewport: { width: 1440, height: 800 },
      hasTouch: true,
      reducedMotion: reduced ? "reduce" : "no-preference",
    });
    page.setDefaultTimeout(5000);
    page.on("pageerror", (e) => errors.push(e.message));
    await mockWorkspace(page, errors);
    const $ = (s) => page.locator(s);
    const show = $("#showNav"),
      hide = $("#hideNav");
    async function check(open, restored = false) {
      await $("#query").waitFor();
      const state = await page.evaluate(async () => {
        const frame = () => new Promise(requestAnimationFrame);
        await document.fonts.ready;
        await frame();
        const nodes = document.querySelectorAll(
          "#shell,#rail,main,#shade,header",
        );
        const transitions = [...nodes]
          .flatMap((node) => node.getAnimations())
          .filter((a) => a.effect.getTiming().iterations !== Infinity);
        await Promise.allSettled(transitions.map((a) => a.finished));
        await frame();
        const root = document.documentElement;
        const rail = document.querySelector("#rail");
        return {
          expanded: document.querySelector("#showNav").ariaExpanded,
          drawer: document.querySelector("#shell").classList.contains("drawer"),
          locked: document.querySelector("main").inert,
          railInert: rail.inert,
          visible: rail.checkVisibility({ visibilityProperty: true }),
          overflow: root.scrollWidth - root.clientWidth,
          focus: document.activeElement.id,
          moving: transitions.filter((a) => a.effect.getTiming().duration > 1)
            .length,
        };
      });
      const narrow = page.viewportSize().width <= 860;
      assert.equal(state.expanded, String(open));
      assert.equal(state.drawer, narrow && open);
      assert.equal(state.locked, narrow && open);
      assert.equal(state.railInert, !open);
      assert.equal(state.visible, open);
      assert.ok(state.overflow <= 1, "Document overflow: " + state.overflow);
      if (restored) assert.equal(state.focus, "showNav");
      if (reduced) assert.equal(state.moving, 0);
    }

    await page.goto(origin);
    await check(true);
    await hide.click();
    await check(false, true);
    await page.reload();
    await check(false);
    for (const width of [821, 375]) {
      await page.setViewportSize({ width, height: 650 });
      await check(false);
      await $("#query").fill("test");
      await $("#nextPage").tap();
      const anchor = await $("#bars button").first().getAttribute("data-test");
      for (const method of ["toggle", "escape", "shade"]) {
        await show.tap();
        await check(true);
        if (width >= 760) {
          const run = await $("#run").boundingBox();
          assert.ok(run.x + run.width <= width, "Run button left the viewport");
          await $("#bars [data-test='" + anchor + "']").waitFor();
        }
        if (method === "escape") await page.keyboard.press("Escape");
        else if (method === "toggle") await hide.tap();
        else await page.touchscreen.tap(width - 10, 200);
        await check(false, true);
        assert.equal(
          await $("#bars button").first().getAttribute("data-test"),
          anchor,
        );
        assert.equal(await $("#query").inputValue(), "test");
      }
      // Reverse the slide with the report already scrolled down.
      const y = await page.evaluate(async () => {
        window.scrollTo(0, 100);
        const offset = window.scrollY;
        for (const id of ["showNav", "hideNav", "showNav"]) {
          document.getElementById(id).click();
          await new Promise(requestAnimationFrame);
        }
        return offset;
      });
      assert.ok(y > 0, "A scrollable sample report is required");
      await check(true);
      await page.keyboard.press("Escape");
      await check(false, true);
      assert.equal(await page.evaluate(() => window.scrollY), y);
      await page.evaluate(() => window.scrollTo(0, 0));
    }
    await page.setViewportSize({ width: 1440, height: 800 });
    await check(false);
    await show.click();
    await check(true);
    await page.reload();
    await check(true);
    await page.close();
  }
  assert.deepEqual(errors, []);
  console.log(
    "Sidebar persistence, resize, tap, Escape, backdrop, reversal, motion, focus and scroll: OK",
  );
} finally {
  await browser.close();
}
