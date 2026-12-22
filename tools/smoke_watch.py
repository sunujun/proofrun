"""Run against the local Proofrun server. Only a fresh temporary project is changed."""

import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

PORT = int(os.environ.get("PROOFRUN_PORT") or 4598)
URL = f"http://127.0.0.1:{PORT}/api/projects"
LOCAL = build_opener(ProxyHandler({}))
TEST = """import unittest
from basket import amount

class BasketTest(unittest.TestCase):
    def test_private_basket_total(self):
        self.assertEqual(amount(2, 3), 6)
"""
CSV = "before,after\n20,9\n21,8\n19,10\n18,11\n22,12\n"


def api(path="", body=None):
    request = Request(
        URL + path,
        headers={"Content-Type": "application/json", "X-Proofrun": "local"},
        data=None if body is None else json.dumps(body).encode(),
    )
    with LOCAL.open(request, timeout=10) as response:
        return json.load(response)


def when_idle(path, body):
    """Registration and removal can briefly conflict with another run."""
    deadline = time.monotonic() + 30
    while True:
        try:
            return api(path, body)
        except HTTPError as err:
            if err.code != 409 or time.monotonic() >= deadline:
                raise
            time.sleep(0.3)


def saved_run(key, verdict, previous=0):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        status = api()
        if key not in status["watching"]:
            raise RuntimeError(status["watchErrors"].get(key, "Watcher stopped"))
        project = next(p for p in status["projects"] if p["key"] == key)
        number = project["latest"]
        if number and number > previous and key not in status["busy"]:
            run = api(f"/{key}/runs/{number}")
            assert run["trigger"] == "watch" and run["ref"] == "worktree"
            assert run["engine"] == "unittest" and run["verdict"] == verdict
            assert run["counts"]["total"] == 1
            assert run["counts"]["passed" if verdict == "pass" else "failed"] == 1
            return run
        time.sleep(0.35)
    raise TimeoutError(f"No automatic {verdict} run appeared")


def check_summary(item):
    if isinstance(item, dict):
        assert not {"raw", "values"}.intersection(item)
        for value in item.values():
            check_summary(value)
    elif isinstance(item, list):
        for value in item:
            check_summary(value)
    elif isinstance(item, str):
        assert CSV not in item


def check_performance(path):
    assert not api(path)["history"]
    result = api(
        path, {"raw": CSV, "label": "Basket smoke", "unit": "ms", "save": True}
    )
    (saved,) = api(path)["history"]
    for item in (result, saved):
        check_summary(item)
        assert item["outcome"]["before"]["median"] == 20
        assert item["outcome"]["after"]["median"] == 10
        assert item["outcome"]["change"] == -50
    assert saved == {**result, "created": saved["created"]}


def exercise(root, key):
    path = "/" + key
    assert key in api(path + "/watch", {"enabled": True})["watching"]
    app = root / "basket.py"
    app.write_text("def amount(price, count): return price + count\n")
    failed = saved_run(key, "block")
    number = failed["id"]
    baseline = when_idle(path + "/baseline", {"number": number})
    assert baseline["baseline"] == number
    app.write_text("def amount(price, count): return price * count\n")
    passed = saved_run(key, "pass", previous=number)
    assert passed["baseline"] == number
    assert passed["delta"] == {"fixed": 1, "regressed": 0, "added": 0, "removed": 0}
    print("OK · automatic failure → pass, one recovery against baseline")
    check_performance(path + "/perf")
    print("OK · performance summary saved without raw samples")
    draft = api(path + "/draft", {"number": passed["id"], "kind": "pr"})["text"]
    assert "실패 → 통과 1건" in draft
    assert "test_private_basket_total" not in draft and str(root) not in draft
    print("OK · PR draft includes recovery and omits private names")


def cleanup(key):
    path = "/" + key
    try:
        status = api(path + "/watch", {"enabled": False})
        assert key not in status["watching"]
    finally:
        removed = when_idle(path + "/forget", {})
        assert removed["removed"]
    assert all(p["key"] != key for p in api()["projects"])


def main():
    with TemporaryDirectory(prefix="proofrun-watch-smoke-") as directory:
        root = Path(directory).resolve()
        (root / "basket.py").write_text(
            "def amount(price, count): return count * price\n"
        )
        (root / "test_basket.py").write_text(TEST)
        project = {"folder": str(root), "engine": "unittest", "trusted": True}
        key = when_idle("", project)["key"]
        try:
            exercise(root, key)
        finally:
            try:
                cleanup(key)
            except (URLError, ConnectionError, TimeoutError):
                # A server restart clears watchers, but the temporary row can survive.
                time.sleep(5)
                if any(p["key"] == key for p in api()["projects"]):
                    cleanup(key)
    print("OK · watcher disabled and temporary project removed")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable smoke assertions")
    main()
