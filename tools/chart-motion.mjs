// Read-only sidebar motion regression, using a sample report.
import { origin, mockWorkspace } from "./ui-fixtures.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const issues = [];
const browser = await chromium.launch();

async function toggle() {
  const frame = () => new Promise(requestAnimationFrame);
  const $ = (id) => document.getElementById(id);
  const bars = $("bars");
  const initial = [...bars.children];
  const signature = () =>
    [
      $("page").textContent,
      $("chartLegend").textContent,
      bars.textContent,
    ].join("|");
  const labels = signature();
  const counts = new Set();
  const first = bars.getBoundingClientRect();
  const center = (el) => {
    const rect = el.getBoundingClientRect();
    return rect.left + rect.width / 2;
  };
  // A bar should keep its fraction of the plot width. Absolute pixel
  // displacement alone would also flag the intended slide of the chart.
  const fractions = new Map(
    initial.map((el) => [
      el.dataset.test,
      (center(el) - first.left) / first.width,
    ]),
  );
  let drift = 0,
    replaced = false,
    relabeled = false;
  function sample() {
    const box = bars.getBoundingClientRect();
    counts.add(bars.childElementCount);
    replaced ||= initial.some((el, i) => el !== bars.children[i]);
    relabeled ||= signature() !== labels;
    for (const el of bars.children) {
      const fraction = fractions.get(el.dataset.test);
      if (fraction === undefined) continue;
      drift = Math.max(
        drift,
        Math.abs(center(el) - (box.left + fraction * box.width)),
      );
    }
  }
  const opening = $("rail").inert;
  const surfaces = [$("shell"), $("rail"), document.querySelector("main")];
  sample();
  $(opening ? "showNav" : "hideNav").click();
  do {
    await frame();
    sample();
  } while (
    surfaces.some((node) =>
      node.getAnimations().some((a) => a.playState === "running"),
    )
  );
  // Include layout and ResizeObserver callbacks after the last animation frame.
  await frame();
  await frame();
  sample();
  return {
    opening,
    counts: [...counts],
    replaced,
    relabeled,
    drift,
    moved: Math.abs(bars.getBoundingClientRect().left - first.left) > 1,
    toggled: $("rail").inert !== opening,
  };
}

try {
  for (const [width, hasTouch] of [
    [821, false],
    [1024, false],
    [821, true],
    [375, true],
  ]) {
    const page = await browser.newPage({
      serviceWorkers: "block",
      viewport: { width: 1440, height: 940 },
      hasTouch,
      locale: "ko-KR",
      reducedMotion: "no-preference",
    });
    page.setDefaultTimeout(5000);
    page.on("pageerror", (err) => issues.push(err.message));
    await mockWorkspace(page, issues);
    await page.goto(origin);
    const project = "결제 서비스";
    await page.locator("[data-key]").filter({ hasText: project }).click();
    await page.locator("h1").filter({ hasText: project }).waitFor();
    await page.locator("#bars button").first().waitFor();
    await page.setViewportSize({ width, height: 940 });
    await page
      .locator("#rail")
      .waitFor({ state: width <= 860 ? "hidden" : "visible" });
    await page.evaluate(async () => {
      await document.fonts.ready;
      await new Promise(requestAnimationFrame);
      await new Promise(requestAnimationFrame);
    });

    async function roundTrip(view) {
      const tag = width + (hasTouch ? " touch" : " mouse") + " " + view;
      for (let i = 0; i < 2; i++) {
        const result = await page.evaluate(toggle);
        const label = tag + (result.opening ? " open" : " close");
        if (view === "tests" && width === 821 && !hasTouch)
          console.log(
            label,
            result.counts.join("→"),
            "bars, replaced:",
            result.replaced,
            "max drift:",
            result.drift.toFixed(2),
            "px",
          );
        if (
          !result.moved ||
          !result.toggled ||
          result.replaced ||
          result.relabeled ||
          result.counts.length !== 1 ||
          result.drift > 1
        )
          issues.push(label + " " + JSON.stringify(result));
      }
    }
    await roundTrip("tests");
    if (
      (await page.locator("#nextPage").isVisible()) &&
      (await page.locator("#nextPage").isEnabled())
    ) {
      await page.locator("#nextPage").click();
      await roundTrip("second page");
    }
    await page.locator("#fileMode").click();
    await roundTrip("files");
    await page.close();
  }
  assert.deepEqual(issues, []);
  console.log(
    "Sidebar chart identity, labels and relative position across mouse and touch: OK",
  );
} finally {
  await browser.close();
}
