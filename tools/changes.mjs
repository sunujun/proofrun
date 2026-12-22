// Playwright only. Inject example paths in a sample report and fake the clipboard.
import { base, mockWorkspace } from "./ui-fixtures.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const path = 'app/"code" & <img src=x>/한글 파일.ts'.normalize("NFD");
const changes = [
  { path, status: "modified" },
  { path: "app/" + "long_path".repeat(30) + ".css", status: "renamed" },
  { path: "docs/guide.md", status: "added" },
];

const browser = await chromium.launch();
const errors = [];
try {
  for (const width of [1440, 320]) {
    const touch = width === 320;
    const page = await browser.newPage({
      serviceWorkers: "block",
      viewport: { width, height: 780 },
      locale: "ko-KR",
      hasTouch: touch,
      reducedMotion: "reduce",
    });
    page.setDefaultTimeout(4000);
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", {
        value: {
          writeText: async (text) => {
            window.copied = text;
          },
        },
      });
    });
    await mockWorkspace(page, errors, { changes });
    const $ = (selector) => page.locator(selector);
    const hit = (el) => (touch ? el.tap() : el.click());
    await page.goto(base);
    await $("#rows").waitFor();
    await hit($("[data-tab=changed]"));
    const input = $("#changeQuery");
    const shown = $(".changes-list .file:visible");
    const count = $(".changes-tools output");
    await input.waitFor();
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await shown.count(), 3);
    assert.equal(await count.textContent(), "3개");
    assert.equal(await $(".changes-list img").count(), 0);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await page.keyboard.press("/");
    assert.ok(await input.evaluate((el) => document.activeElement === el));
    await input.fill("APP/");
    assert.equal(await shown.count(), 2);
    await input.fill("한글 파일");
    assert.equal(await count.textContent(), "1 / 3개");
    await hit(shown.getByRole("button", { name: /상대 경로 복사/ }));
    assert.equal(await page.evaluate(() => window.copied), path);
    await hit($("[data-tab=tests]"));
    await hit($("[data-tab=changed]"));
    assert.equal(await input.inputValue(), "한글 파일");
    await input.fill("no matches");
    assert.equal(await shown.count(), 0);
    await hit($(".changes-empty button"));
    assert.equal(await input.inputValue(), "");
    assert.equal(await shown.count(), 3);
    assert.ok(await input.evaluate((el) => document.activeElement === el));
    await page.close();
  }
  assert.deepEqual(errors, []);
  console.log(
    "Changed file search, copy, tab state, zero results and narrow layout: OK",
  );
} finally {
  await browser.close();
}
