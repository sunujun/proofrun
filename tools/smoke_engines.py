"""Test all five runners in scratch folders. Fetch uncached npm fixtures on demand."""

import json
import subprocess
import tempfile
import time
from pathlib import Path

from smoke_watch import api, cleanup, when_idle

CLIENT = Path(__file__).resolve().parents[1] / "proofrun"


def perform(engine, root):
    result = subprocess.run(
        [str(CLIENT), "run", ".", "--json"],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode:
        raise RuntimeError(result.stdout[:650] + result.stderr[:300])
    report = json.loads(result.stdout)
    assert (
        report["engine"] == engine
        and report["verdict"] == "pass"
        and report["counts"]["passed"] == 1
    )
    print(engine, report["counts"], report["durationMs"], "ms")
    return report


def check(engine, file, content, version=None):
    with tempfile.TemporaryDirectory(prefix="proofrun-smoke-") as directory:
        root = Path(directory).resolve()
        (root / file).write_text(content)
        if version:
            package = f"{engine}@{version}"
            print(f"Preparing {package} in a temporary folder", flush=True)
            (root / "package.json").write_text(
                '{"private":true,"name":"proofrun-test"}'
            )
            subprocess.run(
                [
                    "npm",
                    "install",
                    "--prefer-offline",
                    "--ignore-scripts",
                    # npm 10 can crash resolving Vitest's optional browser peers.
                    "--legacy-peer-deps",
                    "--include=dev",
                    "--no-fund",
                    "--no-audit",
                    "--save-dev",
                    "--save-exact",
                    package,
                ],
                cwd=root,
                check=True,
                timeout=180,
            )
        found = api("/inspect", {"folder": str(root)})["engines"]
        assert engine in found, (engine, found)
        key = when_idle("", {"folder": str(root), "trusted": True, "engine": engine})[
            "key"
        ]
        try:
            report = perform(engine, root)
            if engine == "unittest":
                when_idle("/" + key + "/baseline", {"number": report["id"]})
                # Separate marker belongs solely to this disposable test. It forces a
                # pass/fail/pass sequence in otherwise independent child processes.
                with tempfile.TemporaryDirectory(prefix="proofrun-counter-") as tmp:
                    flag = repr(str(Path(tmp) / "flag"))
                    (root / file).write_text(
                        "from pathlib import Path\nimport unittest\nclass Flow(unittest.TestCase):\n    def test_open(self):\n        tick=Path("
                        + flag
                        + ")\n        i=int(tick.read_text()) if tick.exists() else 0\n        tick.write_text(str(i+1))\n        self.assertNotEqual(i,1)\n"
                    )
                    job = api("/" + key + "/run", {"repeat": 3})
                    deadline = time.monotonic() + 45
                    while time.monotonic() < deadline:
                        state = api("/jobs/" + job["job"])
                        if "run" in state or "error" in state:
                            break
                        time.sleep(0.3)
                    r = api("/" + key + "/runs/" + str(state["run"]))
                    assert r["verdict"] == "block" and r["unstable"] == 1
                    assert r["tests"][0]["trace"] == ["passed", "failed", "passed"]
                    assert r["delta"]["regressed"] == 1
                    print("Verified mixed statuses", r["tests"][0]["trace"])
        finally:
            cleanup(key)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable smoke assertions")
    check(
        "node",
        "basket.test.js",
        "const test=require('node:test');test('basket',()=>{})",
    )
    check("pytest", "test_basket.py", "def test_price(): assert 2+3==5\n")
    check(
        "unittest",
        "test_basket.py",
        "import unittest\nclass Flow(unittest.TestCase):\n    def test_open(self): self.assertEqual(1,1)\n",
    )
    check(
        "vitest",
        "basket.test.js",
        "import { expect, test } from 'vitest';\n"
        "test('basket', () => { expect(2 * 2).toEqual(4) });\n",
        "4.1.12",
    )
    for version in ("29.7.0", "30.2.0"):
        check(
            "jest",
            "basket.test.js",
            "test('basket',()=>{expect(2*2).toEqual(4)})",
            version,
        )
