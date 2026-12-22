// Reproduce a slow request finishing after another tool has replaced it.
// Only static assets are read from the server. No registered project is needed.
import { origin as base } from "./ui-fixtures.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const score = { median: 12, mean: 12, p95: 13, n: 5 };
const saved = {
  id: 7,
  label: "화면 표시",
  unit: "ms",
  created: "2026-01-01T00:00:00Z",
  outcome: {
    before: score,
    after: score,
    change: 0,
    verdict: "pass",
    budget: 5,
    warnings: [],
  },
};
const project = {
  key: "sample",
  label: "샘플",
  engine: "unittest",
  latest: null,
  baseline: null,
  path: "~/sample",
  source: { git: false, changes: [] },
  history: [],
};
const responses = {
  "GET /api/projects": {
    projects: [project],
    busy: {},
    watching: [],
    watchErrors: {},
  },
  "GET /api/projects/sample": project,
  "GET /api/projects/sample/perf": {
    example: "before,after\n1,2",
    history: [saved],
  },
  "GET /api/projects/sample/locale": { files: ["ko.json", "en.json"] },
  "POST /api/projects/sample/watch": {},
};
const errors = [];
const browser = await chromium.launch();
try {
  for (const width of [320, 1280]) {
    const p = await browser.newPage({
      viewport: { width, height: 700 },
      hasTouch: width === 320,
      reducedMotion: "reduce",
      serviceWorkers: "block",
    });
    p.setDefaultTimeout(4000);
    p.on("pageerror", (err) => errors.push(err.message));
    let hold;
    await p.route("**/*", async (route) => {
      const req = route.request();
      const { origin, pathname } = new URL(req.url());
      const action = req.method() + " " + pathname;
      if (origin === base) {
        if (req.method() === "GET" && !pathname.startsWith("/api/"))
          return route.continue();
        if (hold && pathname.endsWith("/" + hold.tool)) {
          const gate = hold;
          hold = null;

          await gate.release.promise;
          if (!gate.success)
            return route.fulfill({
              status: 503,
              json: { detail: "지연된 오류" },
            });
        }
        if (action === "POST /api/projects/sample/perf")
          return route.fulfill({ status: 400, json: { detail: "잘못된 CSV" } });
        if (Object.hasOwn(responses, action))
          return route.fulfill({ json: responses[action] });
      }
      errors.push(action);
      return route.abort();
    });
    const $ = (s) => p.locator(s);
    const hit = (s) => (width === 320 ? $(s).tap() : $(s).click());
    const tool = async (name) => {
      if ((await $("#showNav").getAttribute("aria-expanded")) === "false")
        await hit("#showNav");
      await hit("[data-tool=" + name + "]");
      await $("#modal").waitFor();
    };
    await p.goto(base);
    await $("#run").waitFor();

    for (const [name, success] of [
      ["perf", false],
      ["locale", false],
      ["watch", false],
      ["watch", true],
    ]) {
      const next = name === "perf" ? "locale" : "perf";
      const gate = (hold = {
        tool: name,
        success,
        started: p.waitForRequest((req) => req.url().endsWith("/" + name)),
        release: Promise.withResolvers(),
      });
      const finished = p.waitForResponse((r) => r.url().endsWith("/" + name));
      await tool(name);
      if (name === "watch") await hit("#toggle");
      await gate.started;
      await hit("#close");
      await tool(next);
      await $(next === "perf" ? "[data-history]" : "#base")
        .first()
        .waitFor();
      gate.release.resolve();
      await (await finished).finished();
      await p.evaluate(
        () =>
          new Promise((r) =>
            requestAnimationFrame(() => requestAnimationFrame(r)),
          ),
      );
      assert.equal(await $("#modal").isVisible(), true);
      assert.equal(await $("#formError").isVisible(), false);
      assert.equal(await $("#toast").isVisible(), false);
      await hit("#close");
    }
    for (const name of ["perf", "locale"]) {
      const gate = (hold = {
        tool: name,
        started: p.waitForRequest((req) => req.url().endsWith("/" + name)),
        release: Promise.withResolvers(),
      });
      await tool(name);
      await gate.started;
      gate.release.resolve();
      await hit(name === "perf" ? "#saved button" : "#localeHint button");
      if (name === "locale") {
        await p.waitForFunction(
          () => document.querySelector("#target")?.value === "en.json",
        );
      } else {
        await $("#raw").fill("invalid");
        await hit("#analyze");
        await $("#formError").waitFor();
        await hit("[data-history]");
        await $("#outJson").waitFor();
        assert.match(await $("#perfResult").innerText(), /저장된 결과 #7/);
        assert.equal(await $("#formError").isVisible(), false);
      }
      await hit("#close");
    }
    console.log(width, "late responses, retries, saved results: OK");
    await p.close();
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
