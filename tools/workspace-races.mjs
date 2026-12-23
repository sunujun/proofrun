// Pause requests at the point where an operator might change projects.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { base, origin, workspaceFixtures } from "./ui-fixtures.mjs";
const browser = await chromium.launch();
try {
  const data = workspaceFixtures(),
    registry = data["/api/projects"];
  const p = await browser.newPage({ reducedMotion: "reduce" });
  const issues = [],
    submitted = [];
  const check = (ok, msg) => {
    if (!ok) issues.push(msg);
  };
  p.on("pageerror", (e) => issues.push(String(e)));
  p.setDefaultTimeout(5000);
  const switched = Promise.withResolvers(),
    opening = Promise.withResolvers();
  await p.route("**/*", async (route) => {
    const req = route.request(),
      u = new URL(req.url());
    if (u.origin !== origin) return route.abort();
    if (!u.pathname.startsWith("/api/")) return route.continue();
    if (u.pathname === "/api/projects/pay") {
      opening.resolve();
      await switched.promise;
    }
    if (req.method() === "POST") {
      submitted.push(u.pathname);
      return route.fulfill({ status: 409, json: { detail: "실행 요청 확인" } });
    }
    return route.fulfill({ json: data[u.pathname] });
  });
  await p.goto(base);
  await p.waitForSelector("#query");
  await p.click("[data-key=pay]");
  await opening.promise;
  await p.keyboard.press("Control+Enter");
  check(
    await p.locator("#run").isDisabled(),
    "old run action enabled during project switch",
  );
  check(
    await p.locator("[data-tool=repeat]").isDisabled(),
    "repeat tool enabled during switch",
  );
  switched.resolve();
  await p.waitForFunction(
    () => document.querySelector("h1")?.textContent === "결제 서비스",
  );
  await p.click("[data-tool=repeat]");
  registry.projects.splice(1, 1);
  await p.waitForFunction(
    () => document.querySelector("h1")?.textContent === "장바구니",
  );
  if (
    (await p.locator("#loop").isVisible()) &&
    (await p.locator("#loop").isEnabled())
  )
    await p.click("#loop");
  if (await p.locator("#modal").isVisible()) await p.keyboard.press("Escape");
  check(
    submitted.length === 0,
    "unexpected execution requests: " + submitted.join(","),
  );
  await p.fill("#query", "계산");
  await p.locator("#query").focus();
  const cart = data["/api/projects/cart"],
    next = { ...cart.history[0], id: 3, trigger: "watch" };
  cart.history.unshift(next);
  registry.projects[0].latest = cart.latest = 3;
  data["/api/projects/cart/runs/3"] = next;
  await p.waitForFunction(() =>
    document.querySelector("#runHistory")?.innerText.includes("#3"),
  );
  check(
    (await p.inputValue("#query")) === "계산",
    "watch replaced the current search",
  );
  check(
    await p.evaluate(() => document.activeElement.id === "query"),
    "watch dropped search focus",
  );
  await p.click("[data-tab=history]");
  await p.click('[data-run="1"]');
  await p.waitForSelector("#latest");
  const latest = { ...next, id: 4 };
  registry.projects[0].latest = cart.latest = 4;
  cart.history.unshift(latest);
  data["/api/projects/cart/runs/4"] = latest;
  await p.waitForResponse((r) => new URL(r.url()).pathname === "/api/projects");
  await p.click("[data-tab=history]");
  check(
    (await p.locator('[data-run="4"]').count()) > 0 ||
      (await p
        .locator('[data-run="4"]')
        .waitFor({ timeout: 1300 })
        .then(
          () => true,
          () => false,
        )),
    "history stayed stale while reading a past run",
  );
  check(
    (await p.innerText("#runHistory")).includes("#1"),
    "poll overwrote inspected run",
  );
  assert.deepEqual(issues, []);
  console.log(
    "Delayed switch, stale repeat, watch search and inspected history: OK",
  );
} finally {
  await browser.close();
}
