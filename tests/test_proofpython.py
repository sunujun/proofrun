"""Exercise real Python subprocesses with throwaway test packages."""

import json
from pathlib import Path

import pytest

from proofpython import available, run


def project(path: Path, text: str, name="tests/test_example.py"):
    file = path / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf8")
    return path


UNIT = """
import unittest
import os

class Example(unittest.TestCase):
    def test_ok(self):
        self.assertNotIn("SHOULD_NOT_INHERIT",os.environ)
    @unittest.skip('SENSITIVE-IN-SKIP')
    def test_skip(self):
        pass
    def test_failure(self):
        self.assertEqual(1,2, 'SECRET_IN_ASSERTION')
"""

PYTEST = """
import pytest
import os
@pytest.mark.parametrize("code", ["secret-id-1", "secret-id-2"])
def test_add(code):
    assert "SHOULD_NOT_INHERIT" not in os.environ
def test_bad():
    assert 0, "SECRET_IN_ASSERTION"
@pytest.mark.skip(reason="SENSITIVE-IN-SKIP")
def test_something():
    pass
"""


@pytest.mark.parametrize(
    "kind,text,passes", [("unittest", UNIT, 1), ("pytest", PYTEST, 2)]
)
def test_python_cases(tmp_path, kind, text, passes, monkeypatch):
    monkeypatch.setenv("SHOULD_NOT_INHERIT", "private-value")
    root = project(tmp_path, text)
    assert kind in available(root)
    d = run(root, kind)
    assert d["framework"] == kind and d["durationMs"] > 0
    tests = d["tests"]
    assert sorted(t["status"] for t in tests) == sorted(
        ["failed", "skipped"] + ["passed"] * passes
    )
    assert len({t["id"] for t in tests}) == len(tests)
    assert all(
        t["file"] == "tests/test_example.py" and t["durationMs"] >= 0 for t in tests
    )
    assert "AssertionError" in next(
        t["message"] for t in tests if t["status"] == "failed"
    )
    data = json.dumps(d)
    assert not any(
        s in data
        for s in [
            str(tmp_path),
            "secret-id",
            "SENSITIVE-IN-SKIP",
            "SECRET_IN_ASSERTION",
            "private-value",
        ]
    )
    copy = project(tmp_path / "other", text)
    assert [t["id"] for t in tests] == [t["id"] for t in run(copy, kind)["tests"]]


@pytest.mark.parametrize("kind", ["pytest", "unittest"])
def test_empty_and_bad_collection(tmp_path, kind):
    assert not available(tmp_path)
    with pytest.raises(RuntimeError, match="수집된 테스트"):
        run(tmp_path, kind)
    project(tmp_path, "import missing_library_test_17047")
    with pytest.raises(RuntimeError, match="불완전"):
        run(tmp_path, kind)


def test_setup_teardown_failures(tmp_path):
    root = project(
        tmp_path,
        """
import pytest
@pytest.fixture
def broken():
    raise TypeError("private info")
@pytest.fixture
def broken_after():
    yield
    raise RuntimeError("private info")
def test_setup(broken):
    pass
def test_cleanup(broken_after):
    pass
""",
    )
    report = run(root, "pytest")
    for case in report["tests"]:
        assert case["status"] == "failed"
        assert ("준비" if case["name"] == "test_setup" else "정리") in case["message"]
    assert len(report["tests"]) == 2


def test_unittest_subtests(tmp_path):
    root = project(
        tmp_path,
        """
import unittest
class Example(unittest.TestCase):
    def test_case(self):
        for i in [1,2]:
            with self.subTest(i=i):
                self.assertEqual(i,2)
""",
        "test_x.py",
    )
    tests = run(root, "unittest")["tests"]
    assert len(tests) == 1 and tests[0]["status"] == "failed"


def test_worker_timeout(tmp_path):
    root = project(tmp_path, "import time; time.sleep(15)")
    with pytest.raises(RuntimeError, match="제한 시간"):
        run(root, "unittest", timeout=0.2)


def test_discovery_ignores_unrelated_dirs(tmp_path):
    assert not available(project(tmp_path, PYTEST, ".venv/lib/test_data.py"))
    assert not available(project(tmp_path, PYTEST, "node_modules/x/test_data.py"))
    with pytest.raises(RuntimeError, match="테스트 방식"):
        run(tmp_path, "not-allowed")


def test_mixed_and_path_protection(tmp_path):
    root = project(tmp_path, UNIT)
    assert available(root) == ["unittest"]
    project(
        root, "class TestFeature:\n    def test_ok(self): pass\n", "test_pure_class.py"
    )
    assert available(root) == ["pytest", "unittest"]
    assert len(run(root, "pytest", source=Path.cwd())["tests"]) == 4


@pytest.mark.parametrize("kind", ["pytest", "unittest"])
def test_dead_worker_is_not_a_pass(tmp_path, kind):
    root = project(tmp_path, "import os; os._exit(0)")
    with pytest.raises(RuntimeError, match="불완전"):
        run(root, kind)
