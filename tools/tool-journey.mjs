// Exercise a sample Python project without creating a run or saving data.
import { base, mockWorkspace } from "./ui-fixtures.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";

const csv = "before,after\n10,8\n11,9\n12,10\n12,9\n11,8";
const browser = await chromium.launch();
const errors = [];
try {
  for (const width of [1440, 375, 320]) {
    const touch = width < 400;
    const page = await browser.newPage({
      serviceWorkers: "block",
      locale: "ko-KR",
      viewport: { width, height: touch ? 655 : 880 },
      reducedMotion: "reduce",
      hasTouch: touch,
    });
    page.setDefaultTimeout(5000);
    page.on("pageerror", (e) => errors.push(e.message));
    const calls = { perf: 0, locale: 0, draft: 0 };
    let held;
    await mockWorkspace(page, errors, {
      async beforePost(kind, body) {
        if (kind === "draft") assert.equal(body.names, false);
        if (kind === "perf") assert.equal(body.save, false);
        calls[kind]++;
        if (held?.kind === kind) await held.release.promise;
      },
    });
    const $ = (selector) => page.locator(selector);
    const tap = async (s) => (touch ? $(s).tap() : $(s).click());
    const menu = async () => {
      if ((await $("#showNav").getAttribute("aria-expanded")) === "false")
        await tap("#showNav");
    };
    const tool = async (t) => {
      await menu();
      await tap("[data-tool=" + t + "]");
      await $("#modal").waitFor();
    };
    const fits = async () =>
      assert.ok(
        await $("#modal").evaluate(
          (el) => el.scrollWidth <= el.clientWidth + 1,
        ),
        "horizontal overflow at " + width,
      );
    const waitReady = async (selector) =>
      page.waitForFunction(
        (s) => !document.querySelector(s).disabled,
        selector,
      );
    const delay = async (kind, button, edit) => {
      held = { kind, release: Promise.withResolvers() };
      try {
        await Promise.all([
          page.waitForRequest(
            (req) => req.method() === "POST" && req.url().endsWith("/" + kind),
          ),
          tap(button),
        ]);
        await edit();
      } finally {
        held.release.resolve();
        held = null;
      }
      await waitReady(button);
    };
    await page.goto(base);
    await $("#rows").waitFor();
    await menu();
    await $("button[data-key]").filter({ hasText: "주문 계산" }).click();
    await $("h1").filter({ hasText: "주문 계산" }).waitFor();

    await tool("draft");
    await waitReady("#copyDoc");
    assert.equal(await $("#names").isChecked(), false);
    await tap("#kind-button");
    await $('[role="option"]')
      .filter({ hasText: "코딩 에이전트 요청서" })
      .click();
    await waitReady("#copyDoc");
    assert.match(await $("#markdown").inputValue(), /코딩 에이전트/);
    assert.equal(calls.draft, 2);
    await fits();
    await tap("#close");

    await tool("perf");
    await $("#raw").fill(csv);
    await $("#metric").fill("렌더링 성능");
    await $("#unit").fill("fps");
    await $("#budget").fill("7");
    await $("#direction").selectOption("high");
    await tap("#analyze");
    await $("#perfResult .result").waitFor();
    const analysis = await $("#perfResult").innerText();
    await tap("#sample");
    assert.equal((await $("#raw").inputValue()) === csv, false);
    assert.equal(await $("#budget").inputValue(), "5");
    assert.equal(await $("#savePerf").isChecked(), false);
    assert.match(await $("#sample").innerText(), /내 입력/);
    await tap("#analyze");
    await $("#perfResult .result").waitFor();
    assert.match(await $("#perfResult").innerText(), /-57.69%/);
    await tap("#sample");
    for (const [field, value] of Object.entries({
      raw: csv,
      metric: "렌더링 성능",
      unit: "fps",
      budget: "7",
      direction: "high",
    }))
      assert.equal(await $("#" + field).inputValue(), value);
    assert.match(await $("#direction-button").textContent(), /클수록/);
    assert.equal(await $("#perfResult").innerText(), analysis);
    assert.equal(calls.perf, 2);
    await fits();
    await $("#savePerf").check();
    await tap("#sample");
    assert.equal(await $("#savePerf").isChecked(), false);
    await delay("perf", "#analyze", () => tap("#sample"));
    assert.equal(await $("#savePerf").isChecked(), true);
    assert.equal(await $("#perfResult .result").count(), 0);
    await tap("#close");
    await tool("perf");
    assert.equal(await $("#raw").inputValue(), "");
    assert.equal(await $("#savePerf").isChecked(), false);
    await tap("#close");

    await tool("locale");
    await page.waitForFunction(() => document.querySelector("#target")?.value);
    const target = await $("#target").inputValue();
    await $("#target").fill((await $("#base").inputValue()) + " ");
    assert.match(await $("#formError").innerText(), /서로 다른/);
    await tap("#audit");
    assert.equal(calls.locale, 0);
    assert.equal(await $("#target").getAttribute("aria-invalid"), "true");
    await $("#target").fill(target);
    assert.equal(await $("#formError").isVisible(), false);
    await tap("#audit");
    await $("#localeResult .result").waitFor();
    assert.equal(await $("#localeResult .file").count(), 4);
    await fits();
    await delay("locale", "#audit", () => tap("#swap"));
    assert.equal(await $("#localeResult .result").count(), 0);
    assert.equal(await $("#base").inputValue(), target);
    await page.close();
  }
  assert.deepEqual(errors, []);
  console.log(
    "1440 / 375 / 320px: anonymous draft, measurement and sample restoration, distinct files, stale responses: OK",
  );
} finally {
  await browser.close();
}
