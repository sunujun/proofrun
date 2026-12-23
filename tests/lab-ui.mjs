// Run with "node tests/lab-ui.mjs". All requests are fulfilled by fixtures.
// Does not access a running server, model, registered project or database.
import { strict as assert } from "node:assert";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 320, height: 700 } });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const row = {
    id: 1,
    title: "파일 저장",
    failed: false,
    js: 5.0001,
    latency: 0,
    expected: "bundle",
    custom: false,
  };
  const batch = {
    id: 7,
    created: "2026-12-01T08:00:00Z",
    scope: "quick",
    models: ["rules"],
    size: 12,
    total: 12,
    progress: 0,
    status: "running",
  };
  const state = {
    cases: [row, { ...row, custom: true, id: 200, title: "개인" }],
    runs: [batch],
    labels: { bundle: "JS 전송량", confirm: "재확인" },
    models: [{ id: "rules", name: "규칙", available: true }],
  };
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  let starts = 0,
    updates = 0,
    details = 0,
    cancels = 0;
  const projects = [
    { key: "one", label: "첫 프로젝트" },
    { key: "two", label: "둘째 프로젝트" },
  ];
  let task = {
    id: 3,
    label: "앱 검증",
    updated: batch.created,
    status: "working",
    files: ["src/app.js"],
    project: "one",
    role: "Codex",
    notes: "기존",
    attempts: 0,
  };
  let edits = 0;
  let evidence, orca;
  let delayed;
  const pause = new Promise((resolve) => {
    delayed = resolve;
  });
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (
      /^\/(?:(?:lab|orca)\.(?:js|css|html)|(?:appearance|choices|helpers)\.js|workspace\.css|(?:proof|lab-icons|icons)\.svg|[\w-]+\.woff2)$/.test(
        path,
      )
    ) {
      return route.fulfill({
        path: fileURLToPath(new URL("../web" + path, import.meta.url)),
      });
    }
    if (path === "/api/lab") {
      if (url.searchParams.get("section") === "logs") {
        await wait(300);
        return route
          .fulfill({ json: { labels: state.labels, logs: [] } })
          .catch(() => {});
      }
      return route.fulfill({ json: state });
    }
    if (path === "/api/lab/runs/7") {
      details++;
      return route.fulfill({ json: { ...batch, cases: [row], results: [] } });
    }
    if (path === "/api/lab/runs/8") return route.fulfill({ json: evidence });
    if (path === "/api/lab/runs/9")
      return route.fulfill({
        status: 404,
        json: { detail: "평가 기록이 없습니다." },
      });
    if (path === "/api/orca") return route.fulfill({ json: orca });
    if (path === "/api/lab/runs/7/progress") {
      updates++;
      return route.fulfill({
        json: { status: batch.status, progress: updates, canceling: false },
      });
    }
    if (path === "/api/lab/runs/7/cancel") {
      cancels++;
      await wait(100);
      batch.status = "error";
      batch.error = "사용자가 중지한 평가입니다.";
      return route.fulfill({ json: { id: 7 } });
    }
    if (path === "/api/lab/run") {
      starts++;
      await wait(100);
      return route.fulfill({
        status: 409,
        json: { detail: "다른 평가가 진행 중입니다." },
      });
    }
    if (path === "/api/projects") return route.fulfill({ json: { projects } });
    if (path === "/api/flow/tasks")
      return route.fulfill({ json: { tasks: [task], overlaps: [] } });
    if (path === "/api/flow/tasks/3") {
      if (route.request().method() === "GET")
        return route.fulfill({ json: task });
      edits++;
      const edit = route.request().postDataJSON();
      if (task.updated !== edit.expectedUpdated)
        return route.fulfill({
          status: 409,
          json: { detail: "다른 창에서 작업을 변경했습니다." },
        });
      task = { ...task, ...edit };
      return route.fulfill({ json: { id: 3 } });
    }
    if (path.startsWith("/api/flow/retro/")) {
      const key = path.split("/").at(-1);
      if (key === "two") await pause;
      const trend = Array.from({ length: 100 }, (_, i) => ({
        id: i + 1,
        verdict: "pass",
        durationMs: i + 1,
        failed: 0,
        unstable: 0,
        created: batch.created,
      }));
      return route.fulfill({
        json: {
          project: key,
          days: 7,
          trend,
          total: 100,
          passRate: 100,
          medianMs: 50.5,
          block: 0,
          review: 0,
          error: 0,
          previous: { total: 0 },
          actions: [key],
          failures: [],
          markdown: key,
        },
      });
    }
    return route.abort();
  });
  await page.goto("http://localhost/lab.html");
  const stop = page.locator('[data-act="stop:7"]');
  await stop.focus();
  await page.waitForFunction(
    () => document.querySelector(".fraction")?.textContent === "2 / 12",
  );
  assert.equal(details, 1, "a poll reloaded the whole snapshot");
  assert.equal(await stop.evaluate((b) => b === document.activeElement), true);
  assert.equal(
    await page.locator("#cases td").nth(2).textContent(),
    "+5.0001%",
  );
  assert.equal(
    await page.locator("#cases td").nth(2).getAttribute("data-label"),
    "JS 전송량",
  );
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.keyboard.press("Enter");
  await page.locator(".alarm").waitFor();
  assert.equal(cancels, 1);
  await page.click("[data-act=start]");
  await page.locator("#popupForm").evaluate((form) => {
    form.requestSubmit();
    form.requestSubmit();
  });
  await page.waitForSelector("#notice:visible");
  assert.equal(starts, 1, "two synchronous submits reached the API");
  await page.keyboard.press("Escape");
  // Escape from removal should restore the edit form and its selected answer.
  await page.click('[data-act="edit:200"]');
  await page.click("#expected-button");
  await page.click("#expected-options-1");
  await page.click('[data-act="removeCase:200"]');
  await page.keyboard.press("Escape");
  assert.equal(await page.inputValue("#popup[open] #expected"), "confirm");
  await page.keyboard.press("Escape");
  await page.click("[data-tab=logs]");
  await page.click("[data-tab=tasks]");
  await page.waitForSelector("h1:has-text('에이전트')");
  await wait(400);
  assert.equal(await page.locator("h1").innerText(), "에이전트 작업");
  const edit = page.locator('[data-act="task:3"]');
  await edit.click();
  await page.fill("[name=notes]", "메모 초안");
  await page.click('[data-act="deleteTask:3"]');
  await page.getByRole("button", { name: "취소" }).click();
  assert.equal(await page.inputValue("#popup[open] [name=notes]"), "메모 초안");
  // Another editor changed only the label. Recheck before combining our notes.

  task = { ...task, label: "최신 버전", updated: "2026-12-01T08:01:00Z" };
  await page.click("[type=submit]");
  await page.waitForSelector("#notice:visible");
  assert.equal(await page.inputValue("[name=label]"), "최신 버전");
  assert.equal(await page.inputValue("[name=notes]"), "메모 초안");
  assert.equal(edits, 1);
  await page.click("[type=submit]");
  await page.waitForSelector("dialog[open]", { state: "hidden" });
  assert.equal(task.notes, "메모 초안");
  assert.equal(task.label, "최신 버전");
  assert.equal(edits, 2);
  // A same-field conflict requires a conscious choice, even after resubmission.
  await edit.click();
  await page.fill("[name=notes]", "새 초안");
  task = { ...task, notes: "다른 창 메모", updated: "2026-12-01T08:02:00Z" };
  await page.click("[type=submit]");
  await page.waitForSelector(".conflict-value");
  assert.equal(await page.innerText(".conflict-value"), "다른 창 메모");
  assert.equal(await page.inputValue("[name=notes]"), "새 초안");
  await page.click("[type=submit]");
  assert.equal(edits, 3);
  assert.equal(task.notes, "다른 창 메모");
  assert(
    await page
      .locator(".conflicts input")
      .evaluate(
        (b) =>
          b.getBoundingClientRect().bottom <
          document.querySelector("#popupForm .end").getBoundingClientRect().top,
      ),
  );
  await page.check(".conflicts input");
  await page.click("[type=submit]");
  await page.waitForSelector("dialog[open]", { state: "hidden" });
  assert.equal(edits, 4);
  assert.equal(task.notes, "새 초안");
  await page.click("[data-tab=retro]");
  const bars = page.locator(".trend button");
  const width = (await bars.last().boundingBox()).width;
  assert(width >= 24);
  const trend = page.locator(".trend");
  assert(
    await trend.evaluate(
      (e) => Math.abs(e.scrollWidth - e.clientWidth - e.scrollLeft) < 2,
    ),
  );
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  assert(
    await bars
      .last()
      .evaluate((b) => parseFloat(getComputedStyle(b, "::before").height) > 80),
  );
  await bars.last().focus();
  for (const [key, run] of [
    ["ArrowLeft", 99],
    ["Home", 1],
    ["ArrowRight", 2],
    ["End", 100],
  ]) {
    await page.keyboard.press(key);
    assert.equal(
      await page.getAttribute("#barInfo a", "href"),
      "/#run/one/" + run,
    );
    assert.equal(
      await page.getAttribute(".trend button:focus", "aria-current"),
      "true",
    );
  }
  await page.click("#retroProject-button");
  await page.click("#retroProject-options-1");
  assert(await page.locator("[data-act=copy]").isDisabled());
  assert(
    await page
      .locator("[data-act=insight]")
      .evaluate((b) => !!b.closest("[inert]")),
  );
  delayed();
  await page.waitForSelector('#advice:has-text("two")');
  assert(await page.locator("[data-act=copy]").isEnabled());
  assert.equal(await page.getAttribute("#barInfo a", "href"), "/#run/two/100");
  for (const w of [375, 730, 1024, 1440, 320]) {
    await page.setViewportSize({ width: w, height: 700 });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  }
  await page.waitForFunction(
    () =>
      document.querySelector(".trend button:last-child").getBoundingClientRect()
        .right <= innerWidth,
  );
  // Follow real run links locally using fixture responses. Identical package
  // names are common across sibling worktrees in a monorepo.
  const writes = [];
  page.on("request", (r) => {
    if (r.method() !== "GET") writes.push(r.url());
  });
  const fits = async () => {
    for (const width of [1440, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 760 });
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        `${page.url()} exceeds ${width}px`,
      );
      assert(await page.locator(".mast").isVisible());
    }
  };
  Object.assign(projects[0], { label: "app", path: "~/fold-input/app" });
  Object.assign(projects[1], { label: "app", path: "~/fold-sync/app" });
  Object.assign(task, {
    project: "two",
    branch: "feat/sync",
    status: "review",
    files: ["src/" + "a".repeat(120) + ".tsx"],
    attempts: 1,
    run: 81,
    verdict: "pass",
  });
  const trees = projects.map((p) => ({
    id: p.key,
    path: p.path,
    name: p.label,
    branch: "feat/" + p.key,
    engine: "vitest",
    files: task.files,
    status: "pass",
    passed: 1,
    failures: [],
  }));
  const report = {
    id: "0123456789abcd00",
    repo: "fold",
    name: "Fold",
    created: batch.created,
    individual: trees,
    combined: { ...trees[0], passed: 2 },
    overlaps: [],
  };
  orca = {
    available: true,
    groups: [
      {
        id: "other",
        name: "Other",
        trees: trees.map((t) => ({ ...t, id: "other-" + t.id })),
      },
      { id: "fold", name: "Fold", trees },
    ],
    history: [report],
  };
  const sample = { ...row, js: null, latency: null, expected: "confirm" };
  evidence = {
    ...batch,
    id: 8,
    scope: "evidence",
    size: 2,
    status: "done",
    error: null,
    cases: [
      { ...sample, project: "two", run: 81 },
      { ...sample, id: 2, orca: report.id, tree: "two" },
    ],
    results: [
      {
        model: "rules",
        size: 2,
        correct: 2,
        accuracy: 100,
        macroF1: 100,
        classes: [
          {
            id: "bundle",
            support: 0,
            predicted: 0,
            precision: 0,
            recall: 0,
            f1: 0,
          },
          {
            id: "confirm",
            support: 2,
            predicted: 2,
            precision: 100,
            recall: 100,
            f1: 100,
          },
        ],
        confusion: {
          bundle: { bundle: 0, confirm: 0 },
          confirm: { bundle: 0, confirm: 2 },
        },
        predictions: [{ choice: "confirm" }, { choice: "confirm" }],
      },
    ],
  };
  // The linked evaluation is older than the listing, but still stored.
  await page.goto("http://localhost/lab.html#eval/9");
  await page
    .locator("a[href='#eval']")
    .filter({ hasText: "최근 평가 열기" })
    .waitFor();
  await page.goto("http://localhost/lab.html#eval/8");
  await page.locator("#checks tbody").waitFor();
  assert.match(await page.innerText(".compareBox"), /실제 검증 2건/);
  assert.equal(await page.inputValue("#runPick"), "8");
  assert.equal(await page.locator(".scores tbody td").nth(3).innerText(), "—");
  assert.equal(
    await page.locator(".scores tbody td").nth(7).innerText(),
    "100",
  );
  assert.equal(await page.locator("#checks tbody tr").count(), 2);
  assert.equal(await page.locator("#checks td").nth(2).innerText(), "미측정");
  assert.equal(
    await page.getAttribute("#checks .run-link", "href"),
    "/#run/two/81",
  );
  assert.equal(
    await page.locator("#checks .run-link").first().innerText(),
    "프로젝트 실행 #81",
  );
  assert.equal(
    await page.locator("#checks .run-link").last().innerText(),
    "Orca 통합 검사 · 01234567",
  );
  await fits();
  await page.locator("#checks .run-link").last().click();
  await page.waitForSelector(".matrix");
  assert.equal(new URL(page.url()).searchParams.get("run"), report.id);
  await fits();
  orca.history.unshift({ ...report, id: "0123456789abcd01" });
  await page.click("#refresh");
  await page.waitForSelector("#refresh:enabled");
  assert.equal(
    await page.getAttribute("#timeline [aria-current]", "data-index"),
    "1",
  );
  await page.locator("#branches .tasks").last().click();
  await page.waitForSelector("#taskProject-button");
  assert.equal(await page.inputValue("#taskProject"), "two");
  assert.match(await page.innerText("#taskProject-button"), /fold-sync/);
  assert.equal(
    await page.getAttribute(".job .run-link", "href"),
    "/#run/two/81",
  );
  await page.click(".job summary");
  await fits();
  await page.click("[data-act=newTask]");
  assert.equal(await page.inputValue("#project"), "two");
  assert.match(await page.innerText("#project-button"), /fold-sync/);
  await page.keyboard.press("Escape");
  await page.click('[data-act="retro:two"]');
  await page.waitForSelector('#advice:has-text("two")');
  await page.reload();
  await page.waitForSelector('#advice:has-text("two")');
  assert.equal(
    await page.getAttribute("#orcaLink", "href"),
    "/orca.html?tree=two",
  );
  orca.history = [];
  await page.click("#orcaLink");
  await page.waitForSelector("#repository-button");
  assert.equal(await page.innerText("#repository-button"), "Fold");
  await page.goto("http://localhost/orca.html?run=" + report.id);
  await page.locator("#problem").waitFor();
  assert.equal(await page.isVisible("#panels"), false);
  assert.deepEqual(writes, []);
  assert.deepEqual(errors, []);
  console.log(
    "Lab polling, cancellation, concurrent edits, draft restore, 100-run navigation, worktree links and evidence passed",
  );
} finally {
  await browser.close();
}
