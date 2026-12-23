// Read-only smoke test of a local run. No checks or agent sessions are started.
import assert from "node:assert/strict";
import { chromium } from "playwright";

const port = process.env.PROOFRUN_PORT || "4598";
assert.match(port, /^\d{1,5}$/);
const base = "http://127.0.0.1:" + port;
const { history, groups } = await (await fetch(base + "/api/orca")).json();
const targets = ["pass", "fail"].map((status) =>
  history.find(
    (row) =>
      row.combined.status === status &&
      row.individual.every((item) =>
        groups
          .find((g) => g.id === row.repo)
          ?.trees.some((tree) => tree.id === item.id),
      ),
  ),
);
assert(targets.every(Boolean), "먼저 통과와 실패 기록을 한 건씩 준비하세요.");
const browser = await chromium.launch();
try {
  for (const width of [1440, 390, 320]) {
    const page = await browser.newPage({
      viewport: { width, height: width > 600 ? 965 : 850 },
      hasTouch: width < 600,
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (req) => {
      if (req.method() !== "GET" || !req.url().startsWith(base + "/"))
        errors.push(req.method() + " " + req.url());
    });
    for (const row of targets) {
      const listing = page.waitForResponse(
        (response) => response.url() === base + "/api/orca",
      );
      await page.goto(base + "/orca.html?run=" + row.id);
      const data = await (await listing).json();
      const current = data.groups.find((g) => g.id === row.repo);
      const modified = row.individual.some((item) => {
        const tree = current.trees.find((t) => t.id === item.id);
        return (
          tree.head !== item.head ||
          tree.branch !== item.branch ||
          Boolean(item.fingerprint && tree.fingerprint !== item.fingerprint)
        );
      });
      const report = page.locator("#report");
      await report.locator(".test-outcome").first().waitFor({ timeout: 8000 });
      assert.equal(
        await page.locator("#branches input:checked").count(),
        row.individual.length,
      );
      assert.equal(
        await report.locator(".test-outcome").count(),
        row.individual.length + 1,
      );
      assert.equal(await page.locator("#selectionHint").isVisible(), modified);
      for (const item of row.individual)
        if (item.branch)
          assert.ok(
            (await report.locator(".matrix").innerText()).includes(item.branch),
          );
      assert.equal(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
        true,
      );
      assert.equal(
        await page.locator("#timeline button[aria-current=true]").count(),
        1,
      );
      assert.ok(
        (await report.innerText()).includes("통과 " + row.combined.passed),
      );
      await page.locator("#branches input:checked").first().uncheck();
      await page.locator("#selectionHint button").click();
      assert.equal(
        await page.locator("#branches input:checked").count(),
        row.individual.length,
      );
      await page.locator("#guide").click();
      await page.locator("dialog[open]").waitFor({ timeout: 3000 });
      await page.keyboard.press("Escape");
      assert.deepEqual(errors, []);
    }
    const other = groups.find((g) => g.id !== targets.at(-1).repo);
    if (other) {
      await page.locator(".choice-button").click();
      await page.getByRole("option").nth(groups.indexOf(other)).click();
      assert.equal(new URL(page.url()).searchParams.get("repo"), other.id);
      await page.locator("#branches input:checked").first().uncheck();
      const beforeReload = await page
        .locator("#branches input:checked")
        .count();
      await page.reload();
      await page.locator(".choice-button").waitFor();
      assert.equal(
        await page.locator("#branches input:checked").count(),
        beforeReload,
      );
      assert.equal(
        await page.locator(".choice-button").innerText(),
        other.name,
      );
      await page.locator(".tree summary").first().click();
      await page.reload();
      await page.locator(".tree details[open]").waitFor({ timeout: 4000 });
      assert.equal(
        await page.locator("#branches input:checked").count(),
        beforeReload,
      );
      await page.locator("#refresh").click();
      await page.waitForSelector("#refresh:enabled");
      assert.equal(await page.locator(".tree details[open]").count(), 1);
      assert.equal(
        await page.locator(".choice-button").innerText(),
        other.name,
      );
    }
    assert.deepEqual(errors, []);
    console.log(
      "PASS",
      width,
      "px · local links, selection, help, reload and refresh",
    );
    await page.close();
  }
  // Expand real worktree metadata in memory only. No repository files are created.
  const page = await browser.newPage({ viewport: { width: 320, height: 800 } });
  const target = targets[0];
  const group = structuredClone(groups.find((g) => g.id === target.repo));
  group.trees[0].files = Array.from(
    { length: 10000 },
    (_, i) => "src/long-path/" + i + ".js",
  );
  await page.route(base + "/api/orca", (route) =>
    route.fulfill({
      json: { available: true, groups: [group], history: [target] },
    }),
  );
  await page.goto(base + "/orca.html?run=" + target.id);
  const tree = page.locator(".tree").first();
  await tree.waitFor();
  assert.equal(await tree.locator(".paths li").count(), 0);
  await tree.locator("summary").click();
  await tree.locator(".more-files").waitFor();
  assert.equal(await tree.locator(".paths li").count(), 100);
  await tree.locator(".more-files").click();
  assert.equal(await tree.locator(".paths li").count(), 200);
  assert.equal(
    await tree.locator(".paths li").last().innerText(),
    "src/long-path/199.js",
  );
  console.log("PASS · render 100 of 10,000 paths on demand");
} finally {
  await browser.close();
}
