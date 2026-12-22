// Playwright runs never depend on a registered project or call a live API.
import assert from "node:assert/strict";
const target = new URL(process.env.PROOFRUN_URL || "http://127.0.0.1:4598");
assert.ok(
  target.protocol === "http:" &&
    ["127.0.0.1", "localhost"].includes(target.hostname),
  "Expected a local HTTP server",
);
export const origin = target.origin;
export const base = origin + "/";
export function workspaceFixtures(
  changes = [{ path: "src/orders.test.ts", status: "modified" }],
) {
  const source = { git: true, branch: "main", head: "a".repeat(40), changes };
  const projects = [];
  const payloads = {
    "/api/projects": { projects, busy: {}, watching: [], watchErrors: {} },
  };
  for (const [key, label, total, removed] of [
    ["cart", "장바구니", 22, 0],
    ["pay", "결제 서비스", 29, 2],
    ["stock", "재고 관리", 137, 0],
    ["orders", "주문 계산", 3, 0],
  ]) {
    const repeat = key === "orders" ? 3 : 1;
    const engine = repeat === 3 ? "unittest" : "vitest";
    const sample = (i) => ({
      id: String(i),
      file: "src/order-" + Math.floor(i / 4) + ".test.ts",
      name: "order test case " + i,
      durationMs: ((i * 19) % 50) + 1,
      status: "passed",
      trace: Array(repeat).fill("passed"),
    });
    const tests = Array.from({ length: total }, (_, i) => sample(i));
    const previous = tests
      .slice(1)
      .concat(Array.from({ length: removed }, (_, i) => sample(total + i)));
    function report(id, tests) {
      const durationMs = tests.reduce((ms, t) => ms + t.durationMs, 0);
      return {
        id,
        source,
        engine,
        tests,
        created: "2026-01-0" + id + "T09:00:00Z",
        ref: "worktree",
        trigger: "manual",
        repeat,
        unstable: 0,
        durationMs,
        times: Array(repeat).fill(durationMs),
        verdict: "pass",
        advice: { action: "테스트 결과를 확인하세요." },
        counts: {
          total: tests.length,
          passed: tests.length,
          failed: 0,
          skipped: 0,
        },
        baseline: id === 2 ? 1 : null,
        delta: id === 2 ? { added: 1, removed, regressed: 0, fixed: 0 } : null,
      };
    }
    const row = {
      key,
      label,
      engine,
      baseline: 1,
      latest: 2,
      verdict: "pass",
      source,
      path: "~/examples/" + key,
    };
    const history = [report(2, tests), report(1, previous)];
    projects.push(row);
    const path = "/api/projects/" + key;
    payloads[path] = { ...row, history };
    for (const run of history) payloads[path + "/runs/" + run.id] = run;
    payloads[path + "/perf"] = {
      example: "before,after\n26,11\n27,12\n25,10",
      history: [],
    };
    payloads[path + "/locale"] = { files: ["en.json", "ko.json"] };
  }
  return payloads;
}
function preview(kind, body, project) {
  if (kind === "draft")
    return {
      text:
        body.kind === "agent"
          ? "코딩 에이전트 요청서"
          : "테스트 " + project.history[0].tests.length + "개",
    };
  if (kind === "inspect")
    return { label: "order-service", engines: ["unittest"] };
  if (kind === "locale")
    return {
      counts: {
        total: 4,
        matched: 1,
        missing: 1,
        extra: 1,
        empty: 1,
        placeholder: 1,
      },
      issues: ["missing", "extra", "empty", "placeholder"].map((kind, i) => ({
        kind,
        key: "title." + i,
      })),
    };
  if (kind === "perf" && !body.save) {
    const sample = body.raw.startsWith("before,after\n26,11");
    const score = (median) => ({
      median,
      mean: median,
      p95: median + 1,
      n: sample ? 3 : 5,
    });
    return {
      label: body.label,
      unit: body.unit,
      outcome: {
        before: score(sample ? 26 : 11),
        after: score(sample ? 11 : 9),
        change: sample ? -57.69 : -18.18,
        higherIsBetter: body.higher,
        verdict: "pass",
        budget: body.budget,
        warnings: [],
      },
    };
  }
}
export async function mockWorkspace(page, errors, options = {}) {
  const payloads = workspaceFixtures(options.changes);
  await page.route("**/*", async (route) => {
    const req = route.request(),
      url = new URL(req.url());
    const path = url.pathname;
    if (url.origin === origin) {
      if (req.method() === "GET") {
        if (!path.startsWith("/api/")) return route.continue();
        if (Object.hasOwn(payloads, path))
          return route.fulfill({ json: payloads[path] });
      }
      if (req.method() === "POST") {
        const kind = path.split("/").pop(),
          body = req.postDataJSON();
        await options.beforePost?.(kind, body);
        const json = preview(
          kind,
          body,
          payloads[path.slice(0, path.lastIndexOf("/"))],
        );
        if (json) return route.fulfill({ json });
      }
    }
    errors.push(req.method() + " " + req.url());
    return route.abort();
  });
}
