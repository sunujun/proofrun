// Replay a single sample report in memory. Only local GETs leave the browser.
import { origin, workspaceFixtures } from "./ui-fixtures.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = "/api/projects";
const examples = workspaceFixtures();
function saved(path = "") {
  return examples[base + path];
}
const registry = saved();
const source = registry.projects.find((p) => p.latest && p.verdict === "pass");
assert.ok(source, "One passing report is required for the interaction check.");
const project = saved("/" + source.key);
const report = saved("/" + source.key + "/runs/" + source.latest);
const projects = ["alpha", "beta"].map((key, i) => ({
  ...source,
  key,
  label: key,
  latest: (i + 1) * 100,
  baseline: null,
}));
const payloads = new Map([
  [base, { ...registry, projects, busy: {}, watching: [], watchErrors: {} }],
]);
for (const row of projects) {
  const history = [0, 1, 2, 3].map((offset) => ({
    ...project.history.find((item) => item.id === source.latest),
    id: row.latest - offset,
  }));
  const path = base + "/" + row.key;
  payloads.set(path, { ...row, history, source: report.source });
  for (const { id } of history) {
    payloads.set(path + "/runs/" + id, {
      ...report,
      id,
      baseline: id === row.latest ? id - 3 : null,
      delta:
        id === row.latest
          ? { added: 0, fixed: 0, removed: 0, regressed: 0 }
          : null,
    });
  }
}

const browser = await chromium.launch();
const issues = [];
const gates = new Map();
try {
  const page = await browser.newPage({
    serviceWorkers: "block",
    locale: "ko-KR",
    viewport: { width: 1440, height: 940 },
  });
  page.setDefaultTimeout(4000);
  page.on("pageerror", (e) => issues.push(e.message));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const { origin: host, pathname } = new URL(req.url());
    if (host === origin && req.method() === "GET") {
      if (!pathname.startsWith("/api/")) return route.continue();
      if (payloads.has(pathname)) {
        const gate = gates.get(pathname);
        if (gate) await gate.promise;
        return route.fulfill({ json: payloads.get(pathname) });
      }
    }
    issues.push(req.method() + " " + pathname);
    return route.abort();
  });
  // Hold just this response until after we inspect the still-visible view.
  async function hold(path, trigger) {
    const gate = Promise.withResolvers();
    gates.set(base + path, gate);
    const [request] = await Promise.all([
      page.waitForRequest(origin + base + path),
      trigger(),
    ]);
    return async () => {
      gates.delete(base + path);
      gate.resolve();
      await (await request.response())?.finished();
      await page.evaluate(
        () =>
          new Promise((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(resolve)),
          ),
      );
    };
  }
  const $ = (selector) => page.locator(selector);
  const run = (id) =>
    $("#runHistory")
      .filter({ hasText: "#" + id })
      .waitFor();
  const tab = (name) => $('[data-tab="' + name + '"]');
  await page.goto(origin);
  await run(100);
  await page.evaluate(async () => {
    await document.fonts.ready;
    window.blanks = [];
    function sample() {
      for (const selector of ["#title h1", "#runHistory", "#section"]) {
        const el = document.querySelector(selector);
        if (
          !el?.textContent.trim() ||
          !el.checkVisibility({
            opacityProperty: true,
            visibilityProperty: true,
          })
        ) {
          if (!window.blanks.includes(selector)) window.blanks.push(selector);
        }
      }
      if (/불러오는\s*중/.test(document.getElementById("content").innerText))
        window.blanks.push("placeholder");
      requestAnimationFrame(sample);
    }
    sample();
  });

  async function transparent(button, state) {
    const bg = await button.evaluate(async (el) => {
      getComputedStyle(el).backgroundColor;
      await Promise.allSettled(el.getAnimations().map((a) => a.finished));
      return getComputedStyle(el).backgroundColor;
    });
    if (bg !== "rgba(0, 0, 0, 0)") issues.push(state + " filled " + bg);
  }
  for (const theme of ["night", "day"]) {
    if (theme === "day") await $("#theme").click();
    for (const name of ["changed", "history", "tests"]) {
      const button = tab(name);
      await button.hover();
      await transparent(button, theme + " hover " + name);
      await page.mouse.down();
      await transparent(button, theme + " press " + name);
      await page.mouse.up();
      assert.equal(await button.getAttribute("aria-pressed"), "true");
      await transparent(button, theme + " selected " + name);
    }
  }

  const releaseComparison = await hold("/alpha/runs/97", () =>
    tab("review").click(),
  );
  assert.ok(await $("#section").innerText());
  await tab("history").click();
  await tab("review").click();
  await releaseComparison();
  await $("#section .explain").first().waitFor();
  assert.equal(
    await $("#section .explain").count(),
    1,
    "Duplicate baseline details",
  );
  await tab("history").click();
  await $("#section [data-run]").first().waitFor();
  const releaseOld = await hold("/alpha/runs/99", () =>
    $('[data-run="99"]').click(),
  );
  assert.ok(
    await $("#runHistory").isVisible(),
    "Opening a run removed the previous run",
  );
  await $('.recent [data-jump="98"]').click();
  await run(98);
  await releaseOld();
  assert.equal(await $("#runHistory").textContent(), "검증 #98");
  const releaseProject = await hold("/beta", () =>
    $('[data-key="beta"]').click(),
  );
  assert.equal(await $("#title h1").textContent(), "alpha");
  assert.equal(await $("#runHistory").textContent(), "검증 #98");
  await releaseProject();
  await run(200);
  assert.equal(await $("#title h1").textContent(), "beta");
  await tab("review").click();
  await $("#section .explain").waitFor();
  const blankFrames = await page.evaluate(() => window.blanks);
  assert.deepEqual(blankFrames, [], "Blank or loading frame");
  assert.deepEqual(issues, []);
  console.log(
    "Both themes, tab press, delayed comparison, stale response, run and project changes: OK",
  );
} finally {
  for (const gate of gates.values()) gate.resolve();
  await browser.close();
}
