"""Run fixed test adapters on a disposable copy of a *trusted* project.

No package scripts, PATH-resolved test wrappers, package installers, or source
directories are used. Test files and their configs are executable project code:
a fresh HOME and a snapshot are intentionally not advertised as a sandbox.
"""

import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

_RUNNERS = {"vitest": "vitest/vitest.mjs", "jest": "jest/bin/jest.js"}
_SKIP = {"pending", "skipped", "disabled", "todo"}
_OMIT = {"node_modules", "dist", "build", "coverage", "vendor", "Pods", "artifacts"}
_MAX_BYTES = 32 * 1024 * 1024
_RED = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|"
    r"(?:https?://|(?:[A-Za-z]:[\\/]|[/\\]))\S+|[^\s@]+@\S+|"
    r"(?i:(?:bearer|token|password|passwd|secret|auth\w*|api[_-]?key|cookie|credential\w*)\b).*$|"
    r"(?:gh[pousr]_|github_pat_|sk-|AKIA|eyJ)\S+|[a-zA-Z0-9_+-]{30,}"
)


def _has_node_tests(root: Path) -> bool:
    # Native Node's conventional JS filenames. Avoid traversing linked dependencies.
    for folder, dirs, files in os.walk(root):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and d not in _OMIT
            and not (Path(folder) / d).is_symlink()
        ]
        in_test = "test" in Path(folder).relative_to(root).parts
        for name in files:
            if re.search(r"\.[cm]?js$", name) and (
                in_test or re.search(r"^(?:test(?:-.*)?|.+[._-]test)\.[cm]?js$", name)
            ):
                return True
    return False


def available(root: Path) -> list[str]:
    """Detect a declaration even when the dependencies still need installing."""
    root = Path(root)
    try:
        path = root / "package.json"
        pkg = (
            json.loads(path.read_bytes())
            if path.is_file() and path.stat().st_size <= 2_000_000
            else {}
        )
    except (ValueError, OSError):
        pkg = {}
    if not isinstance(pkg, dict):
        pkg = {}
    scripts = pkg.get("scripts")
    test = str(scripts.get("test", "")) if isinstance(scripts, dict) else ""
    found = []
    for name, entry in _RUNNERS.items():
        if (
            any(
                isinstance(pkg.get(k), dict) and name in pkg[k]
                for k in ("devDependencies", "dependencies")
            )
            or re.search(rf"(?<![\w-]){name}(?![\w-])", test)
            or (root / "node_modules" / entry).is_file()
            or any(root.glob(f"{name}.config.*"))
            or (name == "jest" and isinstance(pkg.get("jest"), dict))
        ):
            found.append(name)
    if re.search(r"\bnode\s+[^;&|]*?--test(?:\s|$)", test) or (
        not found and _has_node_tests(root)
    ):
        found.append("node")
    return found


def _label(value: str, length: int) -> str:
    normalized = " ".join(value[:1024].split())
    normalized = _RED.sub("…", normalized)
    return "".join(c for c in normalized if c.isprintable())[:length] or "(제목 없음)"


def _diagnosis(raw: str) -> str:
    # Do not save raw assert values, stack traces, file paths or user data.
    # Vitest includes runWithTimeout in ordinary assertion and type error stacks.
    # The frame name says nothing about why the test failed.
    raw = re.split(r"\n[ \t]*at\s+", raw[:4096], maxsplit=1)[0].strip()
    assertion = "단언 실패 · 기대값과 실제 결과가 다릅니다."
    for pattern, hint in (
        (r"^ReferenceError\b", "ReferenceError · 참조한 값의 정의를 확인하세요."),
        (r"^TypeError\b", "TypeError · 데이터의 타입과 빈 값을 확인하세요."),
        (r"^AssertionError\b", assertion),
        (
            r"\btimed? ?out\b|\bTimeoutError\b|ERR_TEST_TIMEOUT",
            "테스트 제한 시간을 초과했습니다.",
        ),
        (
            r"cannot find module|ERR_MODULE_NOT_FOUND",
            "모듈을 찾을 수 없습니다. 설치 및 import 경로를 확인하세요.",
        ),
        (r"snapshot", "스냅샷 비교에 실패했습니다."),
        (r"ReferenceError", "ReferenceError · 참조한 값의 정의를 확인하세요."),
        (r"TypeError", "TypeError · 데이터의 타입과 빈 값을 확인하세요."),
        (r"assert|expect|ERR_ASSERTION", assertion),
    ):
        if re.search(pattern, raw, re.IGNORECASE):
            return hint
    return "테스트에 실패했습니다. 프로젝트에서 같은 테스트를 실행해 원인을 확인하세요."


def _relative(root: Path, file: str) -> str:
    rel = (root / file).resolve().relative_to(root)
    if not rel.parts or not file:
        raise ValueError("invalid file")
    return "/".join(_label(part, 160) for part in rel.parts)


def _jest_result(report: dict):
    """Vitest JSON and Jest JSON share the testResults/assertionResults schema."""
    if report.get("wasInterrupted") or report.get("numRuntimeErrorTestSuites"):
        raise RuntimeError(
            "테스트 환경 초기화가 실패했습니다. Jest 설정과 의존성을 확인하세요."
        )
    rows = []
    for suite in report["testResults"]:
        assertions = suite["assertionResults"]
        if not assertions or (
            suite["status"] == "failed"
            and not any(a["status"] == "failed" for a in assertions)
        ):
            raise RuntimeError(
                "테스트 파일을 읽지 못했거나 파일 단위 오류가 발생했습니다. 설정, import와 테스트 선언을 확인하세요."
            )
        if suite["status"] not in {"failed", "passed", "skipped", "pending"}:
            raise ValueError("unknown suite status")
        for a in assertions:
            status = "skipped" if a["status"] in _SKIP else a["status"]
            details = a.get("failureMessages") or []
            rows.append(
                (
                    suite["name"],
                    a["fullName"],
                    status,
                    a.get("duration") or 0,
                    details[0] if details else "",
                )
            )
    return (
        rows,
        report["success"],
        (
            report["numTotalTests"],
            report["numPassedTests"],
            report["numFailedTests"],
            report["numPendingTests"] + report.get("numTodoTests", 0),
        ),
    )


# Keep reporter traffic separate from stdout/stderr (including console.log from a
# test file). Emit only execution events; serializing arbitrary thrown objects
# would lose Error.message or fail on cycles.
_REPORTER = """
export default async function* report(events) {
  const stack = [];
  for await (const {type,data:d} of events) {
    if (type === 'test:start') stack[d.nesting] = d.name;
    if (type === 'test:summary' && !d.file)
      yield JSON.stringify({counts:d.counts,success:d.success})+'\\n';
    if ((type !== 'test:pass' && type !== 'test:fail') || d.details.type==='suite') continue;
    const status = d.todo || d.skip ? 'skipped' : type === 'test:pass' ? 'passed' : 'failed';
    const name = [...stack.slice(0,d.nesting),d.name].join(' › ');
    yield JSON.stringify({file:d.file,name,status,ms:d.details.duration_ms,
        line:d.line,column:d.column,error:(d.details.error?.cause?.name||'')+' '+(d.details.error?.message || '')})+'\\n';
  }
}
"""


def _node_result(report: str):
    rows = []
    summary = None
    empty_files = 0
    for line in report.splitlines():
        row = json.loads(line)
        if summary is not None:
            raise ValueError("unexpected trailing result")
        if "counts" in row:
            summary = row
            continue
        # Node treats an empty *.test.js file as a passing file-level subtest.
        if row["line"] == row["column"] == 1 and (
            row["name"] == row["file"] or row["file"].endswith("/" + row["name"])
        ):
            if row["status"] != "passed":
                raise RuntimeError(
                    "테스트 파일의 초기화 오류나 import 경로를 확인하세요."
                )
            # Files in test/ can contain shared helpers. Never count them as tests.
            empty_files += 1
            continue
        rows.append((row["file"], row["name"], row["status"], row["ms"], row["error"]))
    if summary is None:
        raise RuntimeError(
            "Node 테스트 요약이 없습니다. Node.js 22.13 이상과 테스트 파일을 확인하세요."
        )
    counts = summary["counts"]
    return (
        rows,
        summary["success"],
        (
            counts["tests"] - empty_files,
            counts["passed"] - empty_files,
            counts["failed"],
            counts["skipped"] + counts["todo"],
        ),
    )


def _parse(root: Path, kind: str, report: str, exitcode: int):
    rows, success, expected = (
        _node_result(report) if kind == "node" else _jest_result(json.loads(report))
    )
    if not rows:
        raise RuntimeError(
            "실행할 테스트가 없습니다. 테스트 파일 이름과 검사 범위를 확인하세요."
        )
    tests = []
    duplicates = Counter()
    for file, title, status, duration, raw in rows:
        if (
            status not in {"passed", "failed", "skipped"}
            or type(duration) not in (int, float)
            or not math.isfinite(duration)
            or duration < 0
        ):
            raise ValueError("invalid test status or time")
        rel = _relative(root, file)
        # Disambiguate repeated titles within the same suite without depending on
        # other test files' completion order or the generated snapshot path.
        key = "\0".join((kind, rel, title.replace(str(root), "<root>")))
        duplicates[key] += 1
        identifier = hashlib.sha256(f"{key}\0{duplicates[key]}".encode()).hexdigest()[
            :24
        ]
        tests.append(
            {
                "id": identifier,
                "file": rel,
                "name": _label(title.replace(str(root), "<root>"), 200),
                "status": status,
                "durationMs": round(duration, 3),
                "message": _diagnosis(raw) if status == "failed" else "",
            }
        )
    actual = Counter(t["status"] for t in tests)
    if (
        any(type(n) is not int or n < 0 for n in expected)
        or (len(tests), actual["passed"], actual["failed"], actual["skipped"])
        != expected
        or success is not (actual["failed"] == 0)
        or exitcode != int(not success)
    ):
        raise ValueError("exit status or test counts inconsistent")
    return sorted(tests, key=lambda t: (t["file"], t["name"], t["id"]))


def _execute(args: list[str], root: Path, temp: Path, timeout: int) -> int:
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "LANG": "en_US.UTF-8",
        "CI": "1",
        "TMPDIR": str(temp),
        "HOME": str(temp),
        "XDG_CACHE_HOME": str(temp),
    }
    proc = subprocess.Popen(
        args,
        cwd=root,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"검사 시간이 {timeout}초를 넘었습니다. 중단된 테스트와 타이머를 확인하세요."
        ) from None
    finally:
        # Workers occasionally outlive their parent, including on a timeout.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def run(root: Path, kind: str, timeout: int = 120) -> dict:
    """Test a trusted temporary snapshot. Missing or incoherent evidence is fatal."""
    root = Path(root).resolve()
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js를 설치하고 PATH를 확인하세요.")
    if kind not in (*_RUNNERS, "node") or not root.is_dir() or timeout <= 0:
        raise RuntimeError("프로젝트와 테스트 실행기 설정을 확인하세요.")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="proofnode-") as temporary:
        temp = Path(temporary)
        output = temp / "results.json"
        if kind == "node":
            reporter = temp / "report.mjs"
            reporter.write_text(_REPORTER)
            args = [
                node,
                "--test",
                "--test-concurrency=4",
                f"--test-reporter={reporter}",
                f"--test-reporter-destination={output}",
            ]
        else:
            entry = root / "node_modules" / _RUNNERS[kind]
            if not entry.is_file():
                raise RuntimeError(
                    f"{kind} 실행 파일이 없습니다. 로컬 프로젝트에 의존성을 설치하세요."
                )
            if kind == "vitest":
                args = [
                    node,
                    str(entry),
                    "run",
                    "--reporter=json",
                    f"--outputFile={output}",
                    "--no-cache",
                    "--coverage=false",
                    "--maxWorkers=4",
                ]
            else:
                args = [
                    node,
                    str(entry),
                    "--ci",
                    "--runInBand",
                    "--no-watchman",
                    "--no-cache",
                    "--coverage=false",
                    "--json",
                    f"--outputFile={output}",
                ]
        try:
            code = _execute(args, root, temp, timeout)
            if code not in (0, 1) or not output.is_file():
                raise RuntimeError(
                    f"{kind} 실행 결과가 없습니다. 버전, 테스트 파일 및 프로젝트 설정을 확인하세요."
                )
            if output.stat().st_size > _MAX_BYTES:
                raise RuntimeError(
                    "테스트 결과가 32MiB를 초과했습니다. 테스트 범위를 나눠 실행하세요."
                )
            tests = _parse(root, kind, output.read_text(encoding="utf-8"), code)
        except (
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            IndexError,
            OSError,
            OverflowError,
            RecursionError,
        ):
            raise RuntimeError(
                f"{kind} 검증 결과가 불완전합니다. 실행 오류와 테스트 설정을 확인하세요."
            ) from None
    return {
        "framework": kind,
        "durationMs": round(1000 * (time.monotonic() - start)),
        "tests": tests,
    }
