// Registration walkthrough. The registry and every API endpoint are in memory.
import { origin } from "./ui-fixtures.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";

const browser = await chromium.launch();
const errors = [];
try {
  for (const width of [375, 1280]) {
    const page = await browser.newPage({
      viewport: { width, height: 655 },
      locale: "ko-KR",
      hasTouch: width < 700,
      reducedMotion: "reduce",
      serviceWorkers: "block",
    });
    page.setDefaultTimeout(4500);
    page.on("pageerror", (e) => errors.push(e.message));
    let project, gate;
    const saves = [];
    await page.route("**/*", async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      const action = req.method() + " " + url.pathname;
      if (url.origin === origin) {
        if (req.method() === "GET" && !url.pathname.startsWith("/api/"))
          return route.continue();
        if (action === "GET /api/projects")
          return route.fulfill({
            json: {
              projects: project ? [project] : [],
              busy: {},
              watching: [],
            },
          });
        if (action === "GET /api/projects/local" && project)
          return route.fulfill({ json: project });
        if (action === "POST /api/projects/local/forget") {
          project = null;
          return route.fulfill({ json: { removed: true } });
        }
        if (action === "POST /api/projects/inspect") {
          const { folder } = req.postDataJSON();
          if (folder.startsWith("/slow")) await gate.promise;
          if (folder.endsWith("bad"))
            return route.fulfill({
              status: 400,
              json: { detail: "등록할 폴더를 찾을 수 없습니다." },
            });
          return route.fulfill({
            json: {
              label: folder.split("/").pop(),
              engines: [folder === "/web" ? "vitest" : "unittest"],
            },
          });
        }
        if (action === "POST /api/projects") {
          const body = req.postDataJSON();
          saves.push(body);
          project = {
            key: "local",
            label: body.label,
            engine: body.engine,
            path: body.folder,
            source: { git: false, changes: [] },
            history: [],
            latest: null,
          };
          return route.fulfill({ json: { key: project.key } });
        }
      }
      errors.push(action);
      return route.abort();
    });
    const $ = (id) => page.locator("#" + id);
    const active = () => page.evaluate(() => document.activeElement.id);
    const folder = $("folder");
    const detect = async (path) => {
      await folder.fill(path);
      await folder.press("Enter");
    };
    const stale = async (path, move) => {
      gate = Promise.withResolvers();
      const sent = page.waitForRequest((r) => r.url().endsWith("/inspect"));
      await detect(path);
      const request = await sent;
      try {
        await move();
      } finally {
        gate.resolve();
      }
      await (await request.response()).finished();
      await page.evaluate(
        () =>
          new Promise((done) =>
            requestAnimationFrame(() => requestAnimationFrame(done)),
          ),
      );
    };
    await page.goto(origin);
    await $("newProject").waitFor();
    if (await $("rail").evaluate((el) => el.inert)) await $("showNav").click();
    await $("start").click();
    assert.equal(await active(), "folder");
    await page.keyboard.press("Escape");
    await $("modal").waitFor({ state: "hidden" });
    await page.keyboard.press("?");
    await page.getByRole("heading", { name: "처음 사용하기" }).waitFor();
    await $("close").click();
    await $("newProject").click();
    assert.equal(await active(), "folder");
    await detect("   ");
    assert.ok(await $("inspect").isDisabled());
    assert.ok(await $("folderError").isVisible());
    await detect("/bad");
    await page
      .getByText("등록할 폴더를 찾을 수 없습니다.", { exact: true })
      .waitFor();
    assert.equal(await active(), "folder");
    assert.ok(
      await $("folderError").evaluate(
        (el) => el.getBoundingClientRect().bottom < innerHeight,
      ),
    );
    await detect("/order-service");
    await page.getByText("감지한 실행기 · unittest", { exact: true }).waitFor();
    assert.equal(await $("name").inputValue(), "order-service");
    await $("trust").check();
    await folder.fill("/web");
    assert.equal(await $("name").inputValue(), "");
    assert.equal(await $("engine").inputValue(), "auto");
    assert.equal(await $("detected").textContent(), "");
    assert.equal(await $("trust").isChecked(), false);

    await $("name").fill("내 앱");
    await stale("/slow-old", async () => {
      await detect("/web");
      await page.getByText("감지한 실행기 · Vitest", { exact: true }).waitFor();
    });
    assert.equal(await $("name").inputValue(), "내 앱");
    assert.equal(await $("engine").inputValue(), "vitest");
    await $("trust").check();
    await folder.press("Enter");
    await page.locator("#inspect:enabled").waitFor();
    assert.equal(saves.length, 0);
    await $("save").click();
    await page.locator("h1").filter({ hasText: "내 앱" }).waitFor();
    assert.deepEqual(saves, [
      { folder: "/web", label: "내 앱", engine: "vitest", trusted: true },
    ]);

    for (const path of ["/slow-old", "/slow-bad"]) {
      if (width < 700) await $("showNav").click();
      await $("add").click();
      await stale(path, async () => {
        await $("close").click();
        await $("settings").click();
      });
      assert.equal(await active(), "name");
      assert.ok((await folder.getAttribute("readonly")) !== null);
      assert.equal(await $("engine").inputValue(), "vitest");
      assert.equal(await $("detected").textContent(), "");
      assert.ok(await $("folderError").isHidden());
      assert.ok(await $("formError").isHidden());
      await $("close").click();
    }
    await $("settings").click();
    await $("forget").click();
    assert.ok(project);
    assert.equal(await active(), "cancelForget");
    await $("cancelForget").click();
    assert.ok(await $("name").isVisible());
    await $("forget").click();
    await $("yes").click();
    await $("newProject").waitFor();
    assert.equal(project, null);
    await page.close();
  }
  assert.deepEqual(errors, []);
  console.log(
    "Mock registry, first-use focus, Enter, path validation, trust reset, stale inspection, settings: OK",
  );
} finally {
  await browser.close();
}
