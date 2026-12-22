"""Run a trusted Python project in its temporary Proofrun snapshot.

The worker runs with the project's interpreter and only uses that interpreter's
stdlib, plus pytest when requested. This is not a sandbox for untrusted code.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_IGNORE = {
    "node_modules",
    "build",
    "dist",
    "target",
    "vendor",
    "venv",
    "env",
    "site-packages",
    "coverage",
    "__pycache__",
    "artifacts",
}
_KINDS = ("pytest", "unittest")
_EMPTY = "수집된 테스트가 없습니다. 테스트 파일 이름과 실행 방식을 확인하세요."
_INVALID = "Python 검사 결과가 불완전합니다. 수집 오류와 실행 설정을 확인하세요."
_MISSING = "pytest를 가져올 수 없습니다. 프로젝트 가상환경의 의존성을 확인하세요."


def _prefix(file: Path) -> str:
    if file.is_symlink() or not file.is_file():
        return ""
    try:
        with file.open("rb") as stream:
            return stream.read(65536).decode("utf8", errors="ignore")
    except OSError:
        return ""


def available(root: Path) -> list[str]:
    """Detect test frameworks without importing the target package."""
    root = Path(root)
    pytest_hint = any(
        (root / name).is_file() for name in ("pytest.ini", "pytest.toml", ".pytest.ini")
    ) or any(
        "pytest" in _prefix(root / name)
        for name in (
            "pyproject.toml",
            "requirements.txt",
            "requirements-dev.txt",
            "setup.cfg",
            "tox.ini",
        )
    )
    has_unittest = False
    for folder, dirs, names in os.walk(root):
        dirs[:] = [n for n in dirs if n not in _IGNORE and not n.startswith(".")]
        for name in names:
            if name.endswith(".py") and (
                name.startswith("test") or name.endswith("_test.py")
            ):
                file = Path(folder) / name
                if file.is_symlink():
                    continue
                module = _prefix(file)
                unit_module = "TestCase" in module or "load_tests(" in module
                if unit_module and name.startswith("test"):
                    has_unittest = True
                if (name.startswith("test_") or name.endswith("_test.py")) and (
                    not unit_module
                    or "pytest" in module
                    or re.search(r"^(?:async )?def test", module, re.MULTILINE)
                ):
                    pytest_hint = True
        if pytest_hint and has_unittest:
            break
    return (["pytest"] if pytest_hint else []) + (["unittest"] if has_unittest else [])


def _safe_file(file: str | Path) -> str:
    rel = Path(file).resolve().relative_to(Path.cwd().resolve()).as_posix()
    if not rel or len(rel) > 500 or re.search(r"[\x00-\x1f\\]", rel):
        raise ValueError
    return rel


def _row(file: str | Path, name: str, identifier: str) -> dict:
    file = _safe_file(file)
    # Parameter IDs can include raw fixture values. Keep a digest for matching,
    # never copy the full node ID, stdout, assertion text or local paths.
    key = hashlib.sha256((file + "\0" + identifier).encode("utf-8")).hexdigest()[:24]
    label = name.split("[", 1)[0]
    if not re.fullmatch(r"[\w.: -]+", label):
        label = "test"
    suffix = " · " + key[:8] if "[" in name or label == "test" else ""
    return {
        "id": key,
        "file": file,
        "name": label[:180] + suffix,
        "status": "passed",
        "durationMs": 0,
        "message": "",
    }


def _failure(exc, phase: str, lineno: int | None = None) -> str:
    name = getattr(exc, "__name__", "")
    if name not in {
        "AssertionError",
        "TypeError",
        "AttributeError",
        "NameError",
        "ImportError",
        "ModuleNotFoundError",
        "RuntimeError",
        "ValueError",
        "KeyError",
        "IndexError",
        "FileNotFoundError",
        "PermissionError",
        "TimeoutError",
        "OSError",
        "ZeroDivisionError",
        "NotImplementedError",
        "ConnectionError",
    }:
        name = "실패"
    return f"{phase} · {name}" + (f" · {lineno}행" if lineno else "")


class _PytestCases:
    def __init__(self):
        self.items = {}
        self.finished = set()
        self.failures = {}
        self.phases = set()

    def pytest_collection_finish(self, session):
        for item in session.items:
            if item.nodeid in self.items:
                raise ValueError
            self.items[item.nodeid] = _row(
                item.path if hasattr(item, "path") else item.fspath,
                item.nodeid.partition("::")[2],
                item.nodeid,
            )

    def pytest_runtest_makereport(self, item, call):
        if call.excinfo is not None:
            phases = {"setup": "준비", "call": "검사", "teardown": "정리"}
            line = item.location[1]
            self.failures[(item.nodeid, call.when)] = _failure(
                call.excinfo.type,
                phases[call.when],
                line + 1 if line is not None else None,
            )

    def pytest_runtest_logreport(self, report):
        row = self.items[report.nodeid]
        key = (report.nodeid, report.when)
        if key in self.phases or report.outcome not in ("passed", "failed", "skipped"):
            raise ValueError
        self.phases.add(key)
        row["durationMs"] += report.duration * 1000
        if report.failed:
            row["status"] = "failed"
            row["message"] = self.failures.get(key, "검사 실패")
        elif report.skipped and row["status"] != "failed":
            row["status"] = "skipped"
            row["message"] = "예상 실패" if hasattr(report, "wasxfail") else "건너뜀"
        if report.when == "teardown":
            self.finished.add(report.nodeid)

    def run(self):
        import pytest

        code = pytest.main(
            ["-q", "-p", "no:cacheprovider", "-o", "addopts="], plugins=[self]
        )
        if code == 5:
            return []
        if (
            code not in (0, 1)
            or self.finished != self.items.keys()
            or (code == 1)
            != any(row["status"] == "failed" for row in self.items.values())
        ):
            raise ValueError
        return list(self.items.values())


class _UnitCases(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.current = None

    def startTest(self, test):
        super().startTest(test)
        self.started = time.monotonic()
        cls = type(test)
        name = cls.__qualname__ + "." + test._testMethodName
        self.current = _row(inspect.getfile(cls), name, name)

    def stopTest(self, test):
        self.current["durationMs"] = 1000 * (time.monotonic() - self.started)
        self.rows.append(self.current)
        self.current = None
        super().stopTest(test)

    def addFailure(self, test, err):
        if self.current is None:
            # Class/module setup failures aren't individual test outcomes.
            raise ValueError
        self.current.update(status="failed", message=_failure(err[0], "검사"))

    addError = addFailure

    def addUnexpectedSuccess(self, test):
        self.current.update(status="failed", message="예상 실패 항목이 통과했습니다.")

    def addSkip(self, test, reason):
        if self.current is None:
            raise ValueError
        if self.current["status"] != "failed":
            self.current.update(status="skipped", message="건너뜀")

    def addExpectedFailure(self, test, err):
        self.addSkip(test, None)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self.addFailure(test, err)

    def run(self):
        # Python < 3.14 doesn't recurse into test directories without __init__.
        folders = [Path(".")]
        folders.extend(
            d
            for d in (Path("tests"), Path("test"))
            if d.is_dir() and not (d / "__init__.py").is_file()
        )
        for folder in folders:
            loader = unittest.TestLoader()
            suite = loader.discover(str(folder))
            if loader.errors:
                raise ValueError
            expected = suite.countTestCases()
            before = self.testsRun
            suite.run(self)
            if self.testsRun - before != expected:
                raise ValueError
        return self.rows


def _worker(kind: str, target: Path):
    root = Path.cwd().resolve()
    sys.path[:0] = [str(root), str(root / "src")]
    try:
        rows = (_PytestCases() if kind == "pytest" else _UnitCases()).run()
        payload = {"tests": rows}
    except ModuleNotFoundError as exc:
        payload = {"error": "pytest" if exc.name == "pytest" else "runner"}
    except (TypeError, ValueError, RuntimeError, OSError):
        payload = {"error": "runner"}
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf8")


def _interpreter(source: Path | None, kind: str) -> Path:
    if source:
        for dirname in (".venv", "venv"):
            env = source / dirname
            exe = env / "bin/python"
            if (
                exe.is_file()
                and os.access(exe, os.X_OK)
                and (
                    kind == "unittest"
                    or any(
                        (env / "lib").glob("python*/site-packages/pytest/__init__.py")
                    )
                )
            ):
                return exe.absolute()
    return Path(sys.executable)


def _validated(path: Path) -> list:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 20_000_000:
        raise ValueError
    payload = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(payload, dict):
        raise TypeError
    if payload.get("error") == "pytest":
        raise RuntimeError(_MISSING)
    rows = payload["tests"]
    if not isinstance(rows, list):
        raise TypeError
    if not rows:
        raise RuntimeError(_EMPTY)
    seen = set()
    for row in rows:
        if (
            not isinstance(row, dict)
            or not all(
                isinstance(row[k], str)
                for k in ("id", "file", "name", "message", "status")
            )
            or row["status"] not in ("passed", "failed", "skipped")
            or row["id"] in seen
            or not re.fullmatch("[0-9a-f]{24}", row["id"])
            or not row["name"]
            or not row["file"]
            or Path(row["file"]).is_absolute()
            or ".." in Path(row["file"]).parts
            or len(row["message"]) > 250
            or type(row["durationMs"]) not in (float, int)
            or not math.isfinite(row["durationMs"])
            or row["durationMs"] < 0
        ):
            raise ValueError
        seen.add(row["id"])
        row["durationMs"] = round(row["durationMs"], 3)
    return rows


def run(
    root: Path, kind: str, timeout: int = 120, *, source: Path | None = None
) -> dict:
    """Execute only a selected adapter. Do not run arbitrary commands from config."""
    if (
        kind not in _KINDS
        or not isinstance(timeout, (int, float))
        or not 0 < timeout <= 3600
    ):
        raise RuntimeError("Python 테스트 방식과 제한 시간을 확인하세요.")
    started = time.monotonic()
    try:
        root = Path(root).resolve(strict=True)
        exe = _interpreter(Path(source) if source else None, kind)
        with tempfile.TemporaryDirectory(prefix="proofrun-python-") as home:
            file = Path(home) / "proofrun.json"
            env = {
                "PATH": str(exe.parent) + os.pathsep + os.defpath,
                "LANG": "en_US.UTF-8",
                "HOME": home,
                "TMPDIR": home,
                "CI": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONNOUSERSITE": "1",
            }
            with subprocess.Popen(
                [str(exe), "-I", "-B", str(Path(__file__).resolve()), kind, str(file)],
                env=env,
                cwd=root,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ) as proc:
                try:
                    result = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    raise RuntimeError(
                        "Python 테스트 제한 시간을 넘겨 실행을 종료했습니다."
                    ) from None
                finally:
                    # Also clean up accidental background children after a normal exit.
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if result:
                    raise ValueError
            rows = _validated(file)
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        raise RuntimeError(_INVALID) from None
    return {
        "framework": kind,
        "durationMs": round((time.monotonic() - started) * 1000),
        "tests": rows,
    }


if __name__ == "__main__":
    _worker(sys.argv[1], Path(sys.argv[2]))
