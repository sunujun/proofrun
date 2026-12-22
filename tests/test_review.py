import copy
import subprocess

import pytest
from fastapi.testclient import TestClient

import review as core
import server


def test_demo_setup_without_personal_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path / "proofrun")
    demo = tmp_path / "fold-workspace"
    assert server.fold_setup() == {"missing": "repository"}
    assert not demo.exists()
    (demo / ".git").mkdir(parents=True)
    assert server.fold_setup() == {"missing": "dependencies"}
    runner = demo / "node_modules/vitest/vitest.mjs"
    runner.parent.mkdir(parents=True)
    runner.touch()
    assert server.fold_setup() == {"missing": None}


def checks():
    return [
        {"id": k, "count": n, "passed": True, "failedCount": 0}
        for k, n in core.SUITES.items()
    ]


def test_approved_samples():
    core.validate_source(core.SOURCE)


@pytest.mark.parametrize("bad", ["count", "value", "resize", "misreport"])
def test_reject_tampering(bad):
    x = copy.deepcopy(core.SOURCE)
    r = x["after"][0]
    if bad == "count":
        r["samples"].pop()
    if bad == "value":
        r["samples"][0]["cards"] = float("nan")
    if bad == "resize":
        r["width"] = 12
    if bad == "misreport":
        r["median"]["fcpMs"] += 1
    with pytest.raises(ValueError):
        core.validate_source(x)


def test_pg_medians():
    core.initialize()
    for scenario in core.CASES:
        ms, _raw = core.get_evidence(scenario)
        for key in ms:
            for stage in ("before", "after"):
                assert key[stage] == next(
                    x["median"][key["id"]]
                    for x in core.SOURCE[stage]
                    if x["name"] == scenario
                )
    ms, _ = core.get_evidence("large")
    assert core.decide(checks(), ms) == ("review", "bundle")
    assert ms[0]["change"] == -57.7
    assert ms[-1]["change"] == 7.8


def test_failure_has_priority():
    cases = checks()
    cases[0].update(passed=False, failedCount=1)
    assert core.decide(cases, [core.compare("scriptBytes", 100, 113)]) == (
        "block",
        "correctness",
    )


def test_skip_is_not_pass():
    with pytest.raises(ValueError):
        core.decide(checks()[1:], [])


def test_bad_count():
    cases = checks()
    cases[0]["failedCount"] = 1
    with pytest.raises(ValueError):
        core.decide(cases, [])


def test_threshold():
    assert core.decide(checks(), [core.compare("fcpMs", 100, 105)]) == (
        "pass",
        "confirm",
    )
    assert core.decide(checks(), [core.compare("fcpMs", 100, 106)]) == (
        "review",
        "latency",
    )


@pytest.mark.parametrize(
    "answer",
    ["not json", '{"choice":"deploy","model":"X"}', '{"choice":"confirm","model":"X"}'],
)
def test_model_cannot_bypass(answer, monkeypatch):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess([], 0, stdout=answer),
    )
    out = core.advise({}, "correctness")
    assert out["action"] == core.OPTIONS["correctness"] and not out["accepted"]


def test_api(monkeypatch):
    with TestClient(server.app) as c:
        assert c.post("/api/run", json={}).status_code == 403
        h = {"x-proofrun": "local"}
        assert c.post("/api/run", headers=h, json={"command": "ls"}).status_code == 422
        assert (
            c.post("/api/run", headers=h, json={"scenario": "unexpected"}).status_code
            == 422
        )
        assert c.get("/api/report?id=999999").status_code == 404
        assert c.get("/.pg/dsn").status_code == 404
        with server.busy:
            assert c.post("/api/run", headers=h, json={}).status_code == 409
        before = c.get("/api/history").json()
        monkeypatch.setattr(core, "run", lambda *args: 1 / 0)
        assert c.post("/api/run", headers=h, json={}).status_code == 503
        assert before == c.get("/api/history").json()
