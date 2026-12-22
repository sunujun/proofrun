// Render synthetic edge cases. Only static resources are read from the local app.
import { origin } from "./ui-fixtures.mjs";
import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";
import assert from "node:assert/strict";

const out = "artifacts/states";
const widths = [1440, 1024, 768, 390, 320];
const captures = {
  pass: 1440,
  failure: 1024,
  empty: 768,
  error: 390,
  long: 320,
  many: 1440,
  fresh: 390,
};

function fixture(state) {
  const long = state === "long";
  const failure = state === "failure";
  const size = { error: 0, fresh: 0, many: 188 }[state] ?? 12;
  const tests = Array.from({ length: size }, (_, i) => {
    const failed = failure && i === 0;
    const skipped = failure && i === 5;
    const status = failed ? "failed" : skipped ? "skipped" : "passed";
    const name = [
      "rejects duplicate scans",
      "restores pending items",
      "submits a complete order",
      "keeps the original date",
    ][i % 4];
    return {
      id: String(i + 1),
      file:
        "src/" +
        (long ? "international-order-data-".repeat(6) : "orders-") +
        Math.floor(i / 4) +
        ".test.ts",
      name: long ? "orderStateTransition".repeat(8) + i : name,
      durationMs: skipped ? 0 : Number((2.15 + ((i * 17) % 41)).toFixed(2)),
      message: failed
        ? "AssertionError: expected 1, received 2\n  at orders.test.ts:17"
        : "",
      status,
      ...(failure && {
        unstable: failed,
        trace: ["passed", status, "passed"].map((s) =>
          skipped ? "skipped" : s,
        ),
      }),
    };
  });
  const source = {
    git: true,
    branch: long ? "feature/" + "merge-existing-items-".repeat(5) : "main",
    head: "e341fb7".padEnd(40, "a"),
    changes: [
      {
        path: long
          ? "repo/" + "longFilename".repeat(9) + ".ts"
          : "src/store.ts",
        status: "modified",
      },
    ],
  };
  const counts = {
    total: size,
    passed: size - (failure ? 2 : 0),
    failed: failure ? 1 : 0,
    skipped: failure ? 1 : 0,
  };
  const verdict = failure ? "block" : state === "error" ? "error" : "pass";
  const history =
    state === "fresh"
      ? []
      : Array.from({ length: state === "many" ? 100 : 6 }, (_, i) => ({
          id: 120 - i,
          created: new Date(
            Date.UTC(2026, 11, 21, 14, 10 - i * 24),
          ).toISOString(),
          engine: "vitest",
          ref: "worktree",
          trigger: "manual",
          repeat: failure ? 3 : 1,
          counts,
          verdict,
          durationMs: state === "error" ? 0 : 643 + ((i * 71) % 281),
        }));
  const row = {
    key: "7c4db9cb101f",
    label: long
      ? "InventoryReconciliation".repeat(2) + "워크스페이스"
      : "주문 관리",
    path: "~/sample/orders",
    engine: "vitest",
    baseline: null,
    latest: history[0]?.id ?? null,
    verdict: history[0]?.verdict ?? null,
    created: history[0]?.created ?? null,
  };
  const projects = state === "empty" ? [] : [row];
  if (state === "many")
    for (let i = 1; i < 25; i++)
      projects.push({
        ...row,
        key: String(i).padStart(12, "0"),
        label: "검증 예제 " + i,
      });
  const payloads = {
    "/api/projects": {
      projects,
      busy: {},
      watching: [],
      watchErrors: {},
      engines: ["vitest", "jest", "node", "pytest", "unittest"],
    },
    ["/api/projects/" + row.key]: { ...row, source, history },
  };
  for (const item of history)
    payloads["/api/projects/" + row.key + "/runs/" + item.id] = {
      ...item,
      tests,
      source,
      baseline: null,
      delta: null,
      elapsedMs: item.durationMs + 231,
      ...(state === "error"
        ? {
            error:
              "테스트 실행 파일을 찾을 수 없습니다. 의존성과 프로젝트 설정을 확인하세요.",
          }
        : {
            unstable: failure ? 1 : 0,
            times: failure ? [581, item.durationMs, 871] : [item.durationMs],
            advice: {
              model: null,
              accepted: false,
              choice: null,
              action: failure
                ? "결과가 바뀐 테스트를 확인하세요."
                : "변경한 기능을 확인하세요.",
            },
          }),
    };
  return payloads;
}

await mkdir(out, { recursive: true });
const problems = [];
const browser = await chromium.launch();
try {
  for (const [state, captureWidth] of Object.entries(captures)) {
    const page = await browser.newPage({
      serviceWorkers: "block",
      locale: "ko-KR",
      timezoneId: "Asia/Seoul",
      reducedMotion: "reduce",
    });
    page.setDefaultTimeout(5000);
    const data = fixture(state);
    page.on("pageerror", (err) => problems.push(state + ": " + err.message));
    await page.route("**/*", (route) => {
      const request = route.request();
      const { origin: host, pathname } = new URL(request.url());
      if (host === origin && request.method() === "GET") {
        if (!pathname.startsWith("/api/")) return route.continue();
        if (Object.hasOwn(data, pathname))
          return route.fulfill({ json: data[pathname] });
      }
      problems.push(state + ": blocked " + request.method() + " " + pathname);
      return route.abort();
    });
    async function check(tag, width, save) {
      const overflow = await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)),
        );
        const html = document.documentElement,
          modal = document.querySelector("#modal[open]");
        return Math.max(
          html.scrollWidth - html.clientWidth,
          modal ? modal.scrollWidth - modal.clientWidth : 0,
        );
      });
      if (overflow > 1)
        problems.push(
          tag + " at " + width + "px overflowed by " + overflow + "px",
        );
      if (save)
        await page.screenshot({
          path: out + "/" + tag + "-" + width + ".png",
          animations: "disabled",
          fullPage: tag === "long",
        });
    }
    await page.goto(origin);
    if (["pass", "failure", "long", "many"].includes(state))
      await page
        .locator("#rows details")
        .first()
        .waitFor({ state: "attached" });
    else if (state === "empty")
      await page
        .locator("#content")
        .getByRole("button")
        .first()
        .waitFor({ state: "attached" });
    else
      await page.locator('[data-tab="history"]').waitFor({ state: "attached" });
    if (state === "failure") {
      const skipped = page.locator("#bars button.skipped");
      await skipped.waitFor();
      assert.equal(await skipped.locator("i").isVisible(), false);
      assert.ok(await skipped.locator("span").isVisible());
    }
    if (state === "long")
      await page
        .locator("#rows details")
        .first()
        .evaluate((el) => {
          el.open = true;
        });
    for (const width of widths) {
      await page.setViewportSize({ width, height: width < 768 ? 844 : 940 });
      await check(state, width, width === captureWidth);
    }
    if (state === "many") {
      await page.locator('[data-tab="history"]').click();
      await check("history", 320, true);
    }
    if (state === "empty" && (await page.locator("#add").isVisible())) {
      await page.locator("#add").click();
      await page.locator("#modal").waitFor();
      await check("register", 320, true);
    }
    await page.close();
    console.log(state, widths.join("/"));
  }
} finally {
  await browser.close();
}
assert.deepEqual(problems, []);
console.log(
  "No horizontal page overflow or unexpected API requests. Screenshots in " +
    out,
);
