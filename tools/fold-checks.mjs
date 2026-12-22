// Run only the public, measured Fold revision. Working files, local data and .env
// files are never part of the test input. Only grouped counts leave this runner.
import { execFileSync, spawnSync } from "node:child_process";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../../fold-workspace/", import.meta.url));
const revision = "c9a4620a9f2df4f749ad37f90294af8ffd056871";
const groups = [
  ["board", "가상 스크롤·필터", ["board-ui.test.tsx", "kanban.test.ts"]],
  ["edits", "작업 편집·권한", ["editor.test.tsx", "reducer.test.ts"]],
  ["sync", "동시 저장·연결 격리", ["server.test.ts", "rooms.test.ts"]],
  ["notes", "공동 편집·복구", ["notes.test.ts", "notes-view.test.tsx"]],
  ["views", "일정·담당자 표시", ["views.test.tsx", "dialogs.test.tsx"]],
];

function check(dir) {
  const args = process.argv.slice(2);
  if (args.length && (args.length !== 1 || args[0] !== "--negative-control"))
    throw Error("unknown mode");
  const env = {
    PATH: process.env.PATH,
    HOME: dir,
    TMPDIR: dir,
    CI: "1",
    LANG: "en_US.UTF-8",
  };
  const options = {
    env,
    cwd: dir,
    stdio: ["pipe", "pipe", "pipe"],
    timeout: 20000,
    maxBuffer: 8 * 1024 * 1024,
  };
  const archive = execFileSync(
    "git",
    [
      "-C",
      repo,
      "archive",
      "--format=tar",
      revision,
      "--",
      "src",
      "tests",
      "package.json",
      "tsconfig.json",
      "vitest.config.mts",
    ],
    options,
  );
  execFileSync("tar", ["-xf", "-"], { ...options, input: archive });

  if (args[0] === "--negative-control") {
    const window = join(dir, "src/components/CardWindow.tsx");
    const source = readFileSync(window, "utf8");
    if (source.split("overscan: 5,").length !== 2)
      throw Error("cannot inject regression");
    writeFileSync(window, source.replace("overscan: 5,", "overscan: 50,"));
  }

  // Leave Vite’s .vite and .vite-temp caches inside the disposable directory.
  const modules = join(dir, "node_modules");
  mkdirSync(modules);
  for (const name of readdirSync(join(repo, "node_modules"))) {
    if (!name.startsWith("."))
      symlinkSync(join(repo, "node_modules", name), join(modules, name));
  }
  const report = join(dir, "report.json");
  const run = spawnSync(
    process.execPath,
    [
      join(modules, "vitest/vitest.mjs"),
      "run",
      "--reporter=json",
      "--outputFile",
      report,
      "--no-cache",
      "--pool=threads",
      "--maxWorkers=6",
    ],
    options,
  );
  if (run.signal || run.error || ![0, 1].includes(run.status))
    throw Error("runner failed");
  const data = JSON.parse(readFileSync(report, "utf8"));
  const files = new Map(
    data.testResults.map((file) => [basename(file.name), file]),
  );
  const result = groups.map(([id, label, names]) => {
    const suites = names.map((name) => files.get(name));
    if (suites.some((file) => !file?.assertionResults?.length))
      throw Error("missing suite");
    const tests = suites.flatMap((file) => file.assertionResults);
    if (tests.some((test) => !["passed", "failed"].includes(test.status)))
      throw Error("skipped test");
    const failedCount = tests.filter((test) => test.status === "failed").length;
    const passed =
      failedCount === 0 && suites.every((file) => file.status === "passed");
    if (failedCount === 0 && !passed) throw Error("suite-level error");
    const row = { id, label, passed, count: tests.length, failedCount };
    if (args[0] === "--negative-control" && id === "board") {
      const failed = tests.find(
        (t) =>
          t.status === "failed" &&
          t.fullName.includes("renders a window of a large column"),
      );
      const match = failed?.failureMessages
        .join(" ")
        .match(/expected (\d+) to be less than (\d+)/i);
      if (!match || Number(match[1]) < 40 || Number(match[2]) !== 40)
        throw Error("wrong failure");
      row.rendered = Number(match[1]);
      row.limit = Number(match[2]);
    }
    return row;
  });
  const count = result.reduce((sum, row) => sum + row.count, 0);
  const failed = result.reduce((sum, row) => sum + row.failedCount, 0);
  if (
    data.numTotalTests !== count ||
    data.testResults.length !== groups.flatMap((group) => group[2]).length ||
    data.numFailedTests !== failed ||
    data.numPassedTests !== count - failed ||
    data.success !== (failed === 0) ||
    run.status !== Number(failed > 0)
  ) {
    throw Error("incomplete report");
  }
  return result;
}

let scratch;
try {
  scratch = mkdtempSync(join(tmpdir(), "fold-checks-"));
  console.log(JSON.stringify(check(scratch)));
} catch {
  console.error(
    "Fold 검증을 완료할 수 없습니다. 공개 커밋과 설치된 의존성을 확인하세요.",
  );
  process.exitCode = 1;
} finally {
  if (scratch) rmSync(scratch, { recursive: true, force: true });
}
