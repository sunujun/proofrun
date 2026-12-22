// Read existing Fold results only. Block every write, including demo runs.
import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = new URL("/", process.env.PROOFRUN_URL || "http://127.0.0.1:4598")
  .href;
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const errors = [];
const browser = await chromium.launch();
try {
  for (const [width, height] of [
    [320, 640],
    [390, 844],
    [671, 985],
    [1280, 800],
  ]) {
    const touch = width < 600;
    const p = await browser.newPage({
      locale: "ko-KR",
      viewport: { width, height },
      hasTouch: touch,
      reducedMotion: "reduce",
      serviceWorkers: "block",
    });
    p.setDefaultTimeout(4000);
    p.on("pageerror", (e) => errors.push(e.message));
    await p.route("**/*", (route) => {
      const req = route.request();
      if (req.method() === "GET" && req.url().startsWith(base))
        return route.continue();
      errors.push(req.method() + " " + req.url());
      return route.abort();
    });
    await p.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", {
        value: {
          writeText: async (text) => {
            window.copied = text;
          },
        },
      });
    });
    const $ = (s) => p.locator(s);
    const hit = (s) => (touch ? $(s).tap() : $(s).click());
    const layout = async () => {
      const problems = await p.evaluate(() => {
        const issues = [];
        for (const label of document.querySelectorAll(".ticks i")) {
          if (label.getBoundingClientRect().height > 20)
            issues.push("chart label wrapped: " + label.textContent);
        }
        for (const el of document.querySelectorAll(
          "html, dialog[open], [role=listbox]",
        )) {
          if (el.scrollWidth > el.clientWidth + 1)
            issues.push(el.tagName + " overflow");
        }
        for (const use of document.querySelectorAll("svg use")) {
          if (use.getClientRects().length && !use.getBBox().width)
            issues.push(use.getAttribute("href"));
        }
        return issues;
      });
      assert.deepEqual(problems, [], width + "px: " + problems.join(", "));
    };
    await p.goto(base);
    await $("#showNav").waitFor({ state: "attached" });
    if (width === 390 || width === 671) await hit("#theme");
    const appearance = () => $("html").getAttribute("data-appearance");
    const expected = await appearance();
    if (
      !(await $("a[href='/fold.html']").isVisible()) ||
      (await $("#rail").evaluate((el) => el.inert))
    )
      await hit("#showNav");
    await hit("a[href='/fold.html']");
    await $("#run").waitFor();
    await p.evaluate(() => document.fonts.ready);
    assert.equal(
      await appearance(),
      expected,
      "Fold must inherit Proofrun's theme",
    );
    assert.match(await $("h1").innerText(), /Fold/i);
    assert.ok(!(await $("#current").isVisible()));
    if (width === 671) {
      // A late history response must not reopen a dialog after Escape.
      let release;
      const held = new Promise((resolve) => {
        release = resolve;
      });
      await p.route(
        "**/api/history",
        async (route) => {
          await held;
          await route.continue();
        },
        { times: 1 },
      );
      const response = p.waitForResponse(base + "api/history");
      await hit("#history");
      await $("#demoRecords[aria-busy=true]").waitFor();
      await p.keyboard.press("Escape");
      release();
      await (await response).finished();
      await hit("#rules");
      await $("#body h3").first().waitFor();
      await p.keyboard.press("Escape");
      assert.equal(await $("#modal").isVisible(), false);
    }
    if (await $(".empty").isVisible()) {
      if (await $(".setup-actions").isVisible()) {
        assert.match(await $("#run").innerText(), /설치 확인/);
        assert.match(await $(".setup-actions a").getAttribute("href"), /FOLD-DEMO\.md$/);
        await hit("#run");
        await $("#run:enabled").waitFor();
        await layout();
      } else {
        assert.match(await $("#run").innerText(), /첫 검증/);
      }
      await hit("#history");
      await $("#demoRecords:not([aria-busy=true])").waitFor();
      assert.match(
        await $("#demoRecords").innerText(),
        /저장된 기록이 없습니다/,
      );
      await hit("#close");
      await hit("#rules");
      await layout();
      await p.keyboard.press("Escape");
      await hit("#home");
      await p.waitForURL(base);
      await p.close();
      console.log(width, expected, "empty demo: OK");
      continue;
    }
    for (const id of [
      "home",
      "history",
      "rules",
      "fault",
      "run",
      "scenario-button",
      "raw",
      "explain",
    ]) {
      const box = await $("#" + id).boundingBox();
      assert.ok(
        box &&
          box.width &&
          box.height &&
          box.x >= -1 &&
          box.x + box.width <= width + 1,
        id + " at " + width,
      );
    }
    await layout();
    for (const key of ["liveMs", "fcpMs", "scriptBytes"]) {
      await hit('[data-metric="' + key + '"]');
      const pair = $(".pair").last();
      if (touch) await pair.tap();
      else {
        await $("[data-metric=scriptBytes]").focus();
        await p.keyboard.press("Tab");
        assert.ok(
          await $(".pair")
            .first()
            .evaluate((n) => n === document.activeElement),
        );
        await pair.focus();
      }
      assert.ok(await pair.locator("b").isVisible());
      const tip = await pair.locator("b").boundingBox();
      assert.ok(tip.x >= 0 && tip.x + tip.width <= width);
      await layout();
    }
    await hit("#copy");
    await $("#toast").waitFor();
    assert.match(await p.evaluate(() => window.copied), /Fold 보드 검증 #\d+/);
    const metric = ".stat[data-metric='scriptBytes']";
    await hit(metric);
    assert.equal(await $(metric).getAttribute("aria-pressed"), "true");
    const latest = await $("#scenario").inputValue();
    const label = await $("#scenario-button").innerText();
    await hit("#scenario-button");
    await $("[role=listbox]").waitFor();
    await layout();
    await p.keyboard.press("Escape");
    await $("[role=listbox]").waitFor({ state: "hidden" });
    await hit("#scenario-button");
    const other = $("[role=option][aria-selected=false]").first();
    if (touch) await other.tap();
    else await other.click();
    await $("#cancel").waitFor();
    await layout();
    await hit("#cancel");
    await $("dialog").waitFor({ state: "hidden" });
    assert.equal(await $("#scenario").inputValue(), latest);
    assert.equal(await $("#scenario-button").innerText(), label);
    assert.equal(await $(metric).getAttribute("aria-pressed"), "true");
    for (const id of ["raw", "rules", "explain", "fault"]) {
      await hit("#" + id);
      await $("dialog[open]").waitFor();
      await layout();
      await hit("#close");
      await $("dialog").waitFor({ state: "hidden" });
    }
    await hit("#history");
    const previous = $(".log[data-id][aria-current=false]").first();
    await $("#demoRecords:not([aria-busy=true])").waitFor();
    await layout();
    if (await previous.count()) {
      if (touch) await previous.tap();
      else await previous.click();
      await $("#current").waitFor();
      await layout();
      await hit("#current");
      await $("#current").waitFor({ state: "hidden" });
      assert.equal(await $("#scenario").inputValue(), latest);
      assert.equal(await $(metric).getAttribute("aria-pressed"), "true");
    } else {
      assert.equal(await $(".log[aria-current=true]").count(), 1);
      await hit("#close");
    }
    await hit("#home");
    await p.waitForURL(base);
    await $("#showNav").waitFor({ state: "attached" });
    assert.equal(await appearance(), expected);
    await p.close();
    console.log(width, expected, "navigation, chart, menus, dialogs: OK");
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
