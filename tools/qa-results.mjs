// Regression coverage with no project setup or persisted runs.
import { origin } from "./ui-fixtures.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const source = {
  git: true,
  changes: [{ path: "ui/panel.ts", status: "modified" }],
};
const before = ["passed", "passed", "failed", "skipped", "failed", "skipped"];
const after = ["failed", "skipped", "passed", "failed", "skipped", "passed"];
function run(id, states) {
  const tests = Array.from({ length: 42 }, (_, i) => ({
    id: String(i),
    file: "suite-" + Math.floor(i / 6) + ".test.js",
    name: "case-" + i,
    durationMs: i < 6 ? 20 : 1,
    status: states[i] || "passed",
    ...(id === 2 && i === 0
      ? { unstable: true, trace: ["passed", "failed", "passed"] }
      : {}),
  }));
  const count = (status) => tests.filter((t) => t.status === status).length;
  return {
    id,
    source,
    created: "2026-01-01T09:00:00Z",
    engine: "node",
    durationMs: 240,
    tests,
    counts: {
      total: tests.length,
      passed: count("passed"),
      failed: count("failed"),
      skipped: count("skipped"),
    },
    verdict: "block",
    repeat: id === 2 ? 3 : 1,
    unstable: id === 2 ? 1 : 0,
  };
}
const first = run(1, before);
// Simulate a sample report from before "other" was included in delta.
const second = {
  ...run(2, after),
  baseline: 1,
  delta: { added: 0, removed: 0, regressed: 2, fixed: 1 },
};
const project = {
  key: "qa",
  label: "결과 비교",
  engine: "node",
  latest: 2,
  baseline: 1,
};
const fixtures = {
  "/api/fold/setup": { missing: "repository" },
  "/api/projects": { projects: [project], busy: {}, watching: [] },
  "/api/projects/qa": { ...project, source, history: [second, first] },
  "/api/projects/qa/runs/1": first,
  "/api/projects/qa/runs/2": second,
};
const browser = await chromium.launch();
const errors = [];
try {
  const p = await browser.newPage({
    serviceWorkers: "block",
    viewport: { width: 320, height: 680 },
    hasTouch: true,
    locale: "ko-KR",
    reducedMotion: "reduce",
  });
  p.setDefaultTimeout(4000);
  p.on("pageerror", (e) => errors.push(e.message));
  let offline = true;
  let disconnected = true;
  await p.route("**/*", (route) => {
    const request = route.request(),
      url = new URL(request.url());
    if (url.origin === origin && request.method() === "GET") {
      if (!url.pathname.startsWith("/api/")) return route.continue();
      if (url.pathname === "/api/projects" && disconnected)
        return route.abort("connectionrefused");
      if (url.pathname === "/api/report")
        return route.fulfill({
          status: 404,
          json: { detail: "기록이 없습니다." },
        });
      if (url.pathname.endsWith("/runs/1") && offline)
        return route.fulfill({
          status: 503,
          json: { detail: "일시적인 오류" },
        });
      if (Object.hasOwn(fixtures, url.pathname))
        return route.fulfill({ json: fixtures[url.pathname] });
    }
    errors.push(request.method() + " " + url.pathname);
    return route.abort();
  });
  const $ = (s) => p.locator(s);
  await p.goto(origin);
  await $("#retry").waitFor();
  assert.match(await $("#content").innerText(), /로컬 서버/);
  assert.equal(await $("#reset").count(), 0);
  disconnected = false;
  await $("#retry").tap();
  await $("#compare").waitFor();
  await $(".skip").focus();
  await p.keyboard.press("Enter");
  assert.equal(await p.evaluate(() => document.activeElement.id), "work");
  await $("#showNav").tap();
  await $(".wordmark a").tap();
  await $("#compare").waitFor();
  await $("#compare").tap();
  await $(".differences button").waitFor();
  offline = false;
  await $(".differences button").tap();
  await $(".diff-item").first().waitFor();
  assert.equal(await $(".diff-item").count(), 6);
  const diff = await $(".differences").innerText();
  for (const pair of [
    "건너뜀 → 실패",
    "실패 → 건너뜀",
    "건너뜀 → 통과",
    "통과 → 건너뜀",
  ])
    assert.ok(diff.includes(pair));
  await $("[data-tab=tests]").tap();
  await $("#filter").selectOption("unstable");
  assert.equal(await $("#rows article").count(), 1);
  await $("#nextPage").tap();
  const page = await $("#page").innerText();
  await $("#testMode").tap();
  assert.equal(await $("#page").innerText(), page);
  await $("#fileMode").tap();
  await $("#bars button").first().tap();
  assert.equal(await $("#rows details").first().locator("article").count(), 6);
  assert.match(
    await $("#rows details").first().locator("time").first().innerText(),
    /120 ms/,
  );
  await $("#toast button").tap();
  assert.equal(await $("#rows article").count(), 1);
  await $("#testMode").tap();
  assert.equal(await $("#page").innerText(), page);
  await $("#query").fill("case-0");
  await $("#sort").selectOption("time");
  await $("[data-tab=changed]").tap();
  await $("#changeQuery").fill("panel");
  for (const path of ["home", "back"]) {
    await $("#showNav").tap();
    await $(".example").tap();
    await $("#home").waitFor();
    if (path === "home") {
      await $(".setup-actions").waitFor();
      assert.match(await $(".empty").innerText(), /별도의 Fold 저장소/);
      fixtures["/api/fold/setup"].missing = "dependencies";
      await $("#run").tap();
      await $(".empty").filter({ hasText: "패키지를 설치" }).waitFor();
      fixtures["/api/fold/setup"].missing = null;
      await $("#run").tap();
    }
    await $("#run").filter({ hasText: "첫 검증 실행" }).waitFor();
    if (path === "home") await $("#home").tap();
    else await p.goBack();
    await $("#changeQuery").waitFor();
    assert.equal(await $("#changeQuery").inputValue(), "panel");
    await $("[data-tab=tests]").tap();
    assert.equal(await $("#query").inputValue(), "case-0");
    assert.equal(await $("#filter").inputValue(), "unstable");
    assert.equal(await $("#sort").inputValue(), "time");
    assert.equal(await $("#page").innerText(), page);
    if (path === "home") await $("[data-tab=changed]").tap();
  }
  const last = $("#bars button").last();
  await last.focus();
  const index = await last.getAttribute("data-test");
  await p.setViewportSize({ width: 771, height: 900 });
  await p.waitForFunction(
    (old) => document.getElementById("page").innerText !== old,
    page,
  );
  assert.equal(
    await p.evaluate(() => document.activeElement.dataset.test),
    index,
  );
  assert.deepEqual(errors, []);
  console.log(
    "Legacy status changes, retry, grouped totals, search restore, paging and resize focus: OK",
  );
} finally {
  await browser.close();
}
