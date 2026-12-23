import { chromium } from "playwright";
import assert from "node:assert/strict";
import { base, workspaceFixtures, origin } from "./ui-fixtures.mjs";
const browser = await chromium.launch();
try {
  const p = await browser.newPage({
    viewport: { width: 1340, height: 860 },
    reducedMotion: "reduce",
  });
  p.setDefaultTimeout(4500);
  const data = workspaceFixtures();
  const r = data["/api/projects/cart/runs/2"];
  const tests = Array.from({ length: 2500 }, (_, i) => ({
    id: String(i),
    name: "validate " + i,
    file: i < 420 ? "checkout.ts" : "group" + Math.floor(i / 16) + ".ts",
    durationMs: i === 2099 ? 200 : 2,
    status: "passed",
  }));
  Object.assign(r, {
    tests,
    counts: { ...r.counts, total: 2500, passed: 2500 },
  });
  const errors = [];
  let listings = 0;
  p.on("pageerror", (e) => errors.push(e.message));
  await p.route("**/*", (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== origin) return route.abort();
    if (!u.pathname.startsWith("/api/")) return route.continue();
    if (u.pathname === "/api/projects") listings++;
    if (u.pathname.startsWith("/api/flow/retro/"))
      return route.fulfill({
        json: {
          project: u.pathname.split("/").pop(),
          total: 0,
          previous: {},
          trend: [],
          actions: [],
          failures: [],
        },
      });
    if (u.pathname === "/api/lab")
      return route.fulfill({
        json: {
          models: [],
          labels: {},
          runs: [],
          logs: [
            {
              source: "project",
              project: "pay",
              label: "결제 서비스",
              created: r.created,
              id: 1,
              verdict: "pass",
              action: "결과 확인",
            },
          ],
          cases: [],
        },
      });
    assert.ok(data[u.pathname], u.pathname);
    return route.fulfill({ json: data[u.pathname] });
  });
  await p.goto(base);
  await p.waitForSelector("#query");
  await p.fill("#query", "validate");
  const rows = await p.locator("#rows article").count();
  assert.ok(rows > 0 && rows <= 200, "bounded result DOM, got " + rows);
  assert.equal(listings, 1, "duplicate project registry request at startup");
  await p.click("#resultsNext");
  assert.ok((await p.locator("#rows article").count()) > 0);
  const first = await p.locator("#rows article").first().getAttribute("id");
  assert.notEqual(first, "case-0");
  await p.click('a[href="/lab.html"]');
  await p.getByRole("link", {name: "프로젝트 검증", exact: true}).click();
  await p.waitForSelector("#query");
  assert.equal(await p.inputValue("#query"), "validate");
  assert.equal(
    await p.locator("#rows article").first().getAttribute("id"),
    first,
  );
  await p.click("#slowest");
  assert.equal(await p.evaluate(() => document.activeElement.id), "case-2099");
  assert.equal(await p.inputValue("#query"), "validate");
  await p.fill("#query", "validate 2337");
  assert.equal(await p.locator("#rows article").count(), 1);
  await p.click("#slowest");
  assert.equal(await p.evaluate(() => document.activeElement.id), "case-2099");
  await p.getByRole("button", { name: "검색 조건 복원" }).click();
  assert.equal(await p.inputValue("#query"), "validate 2337");
  await p.click("#clearTests");
  await p.setViewportSize({ width: 320, height: 720 });
  assert.equal(
    await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    true,
  );
  await p.click("#resultsNext");
  assert.equal(
    await p.locator("#rows article").first().getAttribute("id"),
    first,
  );
  await p.goto(base + "lab.html#logs");
  await p.waitForSelector(".records");
  assert.equal(
    await p.locator(".records a").count(),
    1,
    "no direct link to the source run",
  );
  await p.click(".records a");
  await p.waitForSelector("#runHistory");
  assert.equal(await p.innerText("#runHistory"), "검증 #1");
  assert.equal(await p.innerText("h1"), "결제 서비스");
  assert.equal(await p.locator("#latest").count(), 1);
  await p.goto(base + "lab.html#retro");
  await p.waitForSelector("#retroProject-button");
  assert.equal(
    await p.inputValue("#retroProject"),
    "pay",
    "retro should retain the project attached to the report",
  );
  assert.deepEqual(errors, []);
  console.log(
    "2,500 tests, oversized file, chart jumps, lab return and narrow paging: OK",
  );
} finally {
  await browser.close();
}
