import { base, mockWorkspace } from "./ui-fixtures.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
await mkdir("artifacts", { recursive: true });
const browser = await chromium.launch();
try {
  const p = await browser.newPage({
    serviceWorkers: "block",
    viewport: { width: 1440, height: 940 },
    locale: "ko-KR",
  });
  const errors = [];
  p.on("pageerror", (err) => {
    errors.push(err.message);
    console.error(err.message);
  });
  p.on("response", (res) => {
    if (res.status() >= 400) errors.push(res.status() + " " + res.url());
  });
  p.setDefaultTimeout(6000);
  const click = async (s) => p.locator(s).first().click();
  const openNav = async () => {
    if ((await p.locator("#showNav").getAttribute("aria-expanded")) === "false")
      await click("#showNav");
  };
  const tool = async (key) => {
    await openNav();
    await click('[data-tool="' + key + '"]');
  };
  const tab = (id) => click('[data-tab="' + id + '"]');
  const shot = async (name) =>
    p.screenshot({ path: "artifacts/" + name + ".png" });
  const close = () => click("#close");
  const waitFor = async (s) => p.locator(s).first().waitFor();
  const goto = async (label) => {
    await openNav();
    await p.locator("[data-key]").filter({ hasText: label }).click();
    await p.locator("h1").filter({ hasText: label }).waitFor();
    await waitFor("#rows details");
  };
  const fits = async () =>
    assert.ok(
      await p.evaluate(
        () =>
          document.documentElement.scrollWidth <= window.innerWidth &&
          (!document.querySelector("dialog").open ||
            document.querySelector("dialog").scrollWidth <=
              document.querySelector("dialog").clientWidth + 1),
      ),
      "Overflow " + p.viewportSize().width,
    );
  await mockWorkspace(p, errors);
  await p.goto(base);
  await waitFor("#rows details");
  if (!(await p.locator("h1").filter({ hasText: "장바구니" }).count()))
    await goto("장바구니");
  await p.evaluate(() => document.fonts.ready);
  await shot("studio");
  for (const w of [1100, 900, 768, 390, 320]) {
    await p.setViewportSize({ width: w, height: 844 });
    await fits();
    if (w === 390) await shot("studio-mobile");
    await tool("repeat");
    await fits();
    await close();
  }
  await p.setViewportSize({ width: 1440, height: 940 });
  await click("#hideNav");
  await p.locator("#rail").waitFor({ state: "hidden" });
  assert.equal(await p.locator("#rail").isVisible(), false);
  await openNav();
  await click('#bars button[data-test="8"]');
  await waitFor("#case-8");
  assert.ok(
    await p.locator("#case-8").evaluate((e) => document.activeElement === e),
  );
  await p.keyboard.press("/");
  assert.ok(
    await p.locator("#query").evaluate((e) => e === document.activeElement),
  );
  await click("#expand");
  assert.equal(await p.locator("#rows details:not([open])").count(), 0);
  await click("#expand");
  assert.equal(await p.locator("#rows details[open]").count(), 0);
  await click("#add");
  await p.locator("#folder").fill("/examples/order-service");
  await click("#inspect");
  await p.locator("#detected").filter({ hasText: "unittest" }).waitFor();
  await close();
  await click("#settings");
  assert.ok((await p.locator("#folder").isEditable()) === false);
  await close();
  await click("summary");
  await p.locator("#query").fill("no-such-test-found-here");
  await waitFor("#rows .hint");
  await tab("changed");
  await tab("tests");
  assert.equal(
    await p.locator("#query").inputValue(),
    "no-such-test-found-here",
  );
  await waitFor("#rows .hint");
  await p.locator("#query").fill("");
  await tab("changed");
  await waitFor(".file");
  await tab("history");
  await waitFor(".history");
  const latest = await p.locator("#runHistory").textContent();
  await p.locator(".history").last().click();
  await waitFor("#latest");
  await click("#latest");
  // The previous rows remain interactive while the new report is fetched.
  await p.locator("#latest").waitFor({ state: "detached" });
  assert.equal(await p.locator("#runHistory").textContent(), latest);
  await waitFor("#rows details");
  await tab("review");
  await waitFor("#section h3");
  await tool("draft");
  await p.waitForFunction(() =>
    document.querySelector("#markdown")?.value.includes("22"),
  );
  await p.locator("#kind").selectOption("agent");
  await p.waitForFunction(() =>
    document.querySelector("#markdown")?.value.includes("코딩 에이전트"),
  );
  await p.locator("#names").check();
  await p.waitForFunction(() => !document.querySelector("#saveDoc").disabled);
  const file = p.waitForEvent("download");
  await click("#saveDoc");
  assert.ok((await file).suggestedFilename().endsWith(".md"));
  await close();
  await goto("결제 서비스");
  await tab("review");
  await p.locator("#section").filter({ hasText: "일치하지 않는" }).waitFor();
  await goto("재고 관리");
  await tool("perf");
  await click("#sample");
  await click("#analyze");
  await p.locator("#perfResult").filter({ hasText: "-57.69%" }).waitFor();
  await shot("studio-perf");
  for (const w of [390, 320]) {
    await p.setViewportSize({ width: w, height: 844 });
    await fits();
  }
  await close();
  await goto("주문 계산");
  await tool("locale");
  await p.waitForFunction(() => document.querySelector("#target")?.value);
  await click("#audit");
  await p.locator("#localeResult").filter({ hasText: "변수 불일치" }).waitFor();
  assert.equal(await p.locator("#localeResult .file").count(), 4);
  await fits();
  await p.setViewportSize({ width: 1440, height: 940 });
  await shot("studio-locale");
  await close();
  await tool("watch");
  await waitFor("#toggle");
  await close();
  await tool("repeat");
  await close();
  await p
    .locator(".hero p")
    .filter({ hasText: "3회" })
    .waitFor({ timeout: 45000 });
  await waitFor("#rows details");
  if (!(await p.locator(".trace").first().isVisible())) await click("summary");
  await waitFor(".trace");
  await p.locator("#filter").selectOption("unstable");
  await waitFor("#rows .hint");
  await goto("장바구니");
  assert.deepEqual(errors, []);
  console.log(
    "4 projects, 5 tools, 6 widths, sample metrics, translation issues, repeated unittest, anonymous and named drafts, download, registration preview: OK",
  );
} finally {
  await browser.close();
}
