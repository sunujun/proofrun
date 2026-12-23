"""Exercise the complete local HTTP contract with disposable Git repositories."""

import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import orca_api
import orca_bridge
import project_api
import review
import server
import snapshots
import workspace as ws

LOCAL = {"X-Proofrun": "local"}
BASE = "/api/orca"


def git(root, *args):
    return (
        subprocess.check_output(
            [
                "git",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "user.name=Proofrun",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "commit.gpgSign=false",
                *args,
            ],
            cwd=root,
        )
        .decode()
        .strip()
    )


@pytest.fixture
def example(tmp_path, monkeypatch):
    monkeypatch.setattr(orca_bridge, "discover", lambda: (False, []))
    main = tmp_path / "demo"
    main.mkdir()
    git(main, "init", "-q", "-b", "main")
    (main / "test_sync.py").write_text(
        "import unittest\nfrom send import send\nclass TestSync(unittest.TestCase):\n def test_base(self): self.assertEqual(send('a'),'a')\n"
    )
    (main / "send.py").write_text("def send(value): return value\n")
    git(main, "add", ".")
    git(main, "commit", "-qm", "base")
    a, b = tmp_path / "left", tmp_path / "right"
    for d in [a, b]:
        git(main, "worktree", "add", "-q", "-b", d.name, str(d))
    (a / "send.py").write_text("def send(value): return value.lower()\n")
    (b / "test_other.py").write_text(
        "import unittest\nfrom send import send\nclass Other(unittest.TestCase):\n def test_case(self): self.assertEqual(send('A'),'A')\n"
    )
    with TestClient(server.app) as client:
        keys = []
        try:
            for path in [a, b]:
                result = client.post(
                    BASE + "/connect",
                    headers=LOCAL,
                    json={"folder": str(path), "agent": "Codex", "engine": "unittest"},
                )
                assert result.status_code == 200, result.text
                data = result.json()
                keys.append(data["id"])
            yield client, {"repo": data["repo"], "trees": keys}, a, b
        finally:
            with review.connect() as db:
                db.execute(
                    "DELETE FROM proof_orca_checks WHERE repo=%s",
                    (orca_api.scope(main)[0],),
                )
            for key in keys:
                ws.forget(key)


def test_full_path_and_offline_history(example):
    client, body, a, b = example
    before = [git(root, "status", "--short") for root in (a, b)]
    git(a, "commit", "-qam", "sender")
    result = client.post(BASE + "/check", headers=LOCAL, json=body)
    assert result.status_code == 200, result.text
    run = result.json()
    assert [r["status"] for r in run["individual"]] == ["pass", "pass"]
    assert run["individual"][0]["files"] == ["send.py"]
    assert run["combined"]["status"] == "fail"
    assert run["combined"]["failed"] == 1
    assert "test_case" in str(run["combined"]["failures"])
    info = client.get(BASE).json()
    assert info["available"] is False and run in info["history"]
    assert not git(a, "status", "--short")
    assert git(b, "status", "--short") == before[1]
    assert not project_api.current
    (b / "test_other.py").write_text(
        (b / "test_other.py").read_text().replace("send('A'),'A'", "send('a'),'a'")
    )
    assert (
        client.post(BASE + "/check", headers=LOCAL, json=body).json()["combined"][
            "status"
        ]
        == "pass"
    )


def test_block_unlinked_foreign_duplicate_and_busy(example):
    client, body, a, _ = example
    route = BASE + "/check"
    assert client.post(route, json=body).status_code == 403
    assert (
        client.post(
            route, json=body, headers={**LOCAL, "Origin": "https://example.org"}
        ).status_code
        == 403
    )
    assert (
        client.post(route, json={**body, "repo": "0" * 24}, headers=LOCAL).status_code
        == 400
    )
    key = body["trees"][0]
    assert (
        client.post(
            route, json={**body, "trees": [key, key]}, headers=LOCAL
        ).status_code
        == 400
    )
    with orca_api._reserve([key]):
        assert client.post(route, json=body, headers=LOCAL).status_code == 409
        assert (
            client.post(
                BASE + "/connect", headers=LOCAL, json={"folder": str(a)}
            ).status_code
            == 409
        )
        assert (
            client.post(
                BASE + "/disconnect", headers=LOCAL, json={"tree": key}
            ).status_code
            == 409
        )
    assert (
        client.post(BASE + "/disconnect", headers=LOCAL, json={"tree": key}).status_code
        == 200
    )
    assert client.post(route, json=body, headers=LOCAL).status_code == 400
    assert ws.resolve(key)[0] == a.resolve()


def test_conflict_retains_evidence(example):
    client, body, _a, b = example
    (b / "send.py").write_text("def send(value): return value.strip()\n")
    r = client.post(BASE + "/check", headers=LOCAL, json=body).json()
    assert r["combined"]["status"] == "conflict" and r["overlaps"] == ["send.py"]
    assert r["combined"]["files"] == ["send.py"]


def test_changes_cannot_pass_during_copy(example, monkeypatch):
    client, body, a, _b = example
    orig = snapshots.prepare

    @contextmanager
    def raced(path):
        if path == a:
            (a / "send.py").write_text("def send(value): return value.upper()\n")
        with orig(path) as source:
            yield source

    monkeypatch.setattr(snapshots, "prepare", raced)
    response = client.post(BASE + "/check", headers=LOCAL, json=body)
    assert response.status_code == 409
    assert a.name in response.text and str(a.parent) not in response.text
    assert "send.py" not in response.text
    assert not project_api.current
    assert not [
        r for r in client.get(BASE).json()["history"] if r["repo"] == body["repo"]
    ]


def test_orca_discovery_drops_terminal_content_and_away_hosts(monkeypatch):
    monkeypatch.setattr(orca_bridge.shutil, "which", lambda _: "/usr/bin/true")

    def result(args, **opts):
        assert "--environment" in args and "local" in args and "--json" in args
        return subprocess.CompletedProcess(
            args,
            0,
            b'{"ok":true,"result":{"worktrees":[{"hostId":"local","path":"/tmp/src","repo":"demo","branch":"refs/heads/feat/a","agents":[{"agentType":"codex","prompt":"PRIVATE"}]},{"hostId":"remote","path":"/tmp/danger"}]}}',
        )

    monkeypatch.setattr(orca_bridge.subprocess, "run", result)
    ok, trees = orca_bridge.discover()
    assert ok and len(trees) == 1 and trees[0]["agent"] == "codex"
    assert "PRIVATE" not in str(trees) and trees[0]["branch"] == "feat/a"


def test_missing_test_cannot_look_green(monkeypatch):
    monkeypatch.setattr(
        ws,
        "execute",
        lambda *args, **kwargs: {
            "durationMs": 1,
            "tests": [{"id": "seen", "status": "passed"}],
        },
    )
    result, _ = orca_api._execute(
        {"id": "combined", "engine": "node", "name": "demo", "files": []},
        Path("."),
        Path("."),
        {"missing", "seen"},
    )
    assert result["status"] == "skipped" and "missing" in result["failures"][0]


def test_uncommitted_work_change_invalidates_previous_pass(example):
    client, body, a, _b = example
    old = client.post(BASE + "/check", headers=LOCAL, json=body).json()["individual"][0]
    (a / "send.py").write_text("def send(value): return value.upper()\n")
    new = next(
        t
        for g in client.get(BASE).json()["groups"]
        for t in g["trees"]
        if t["id"] == old["id"]
    )
    assert new["head"] == old["head"] and new["files"] == old["files"]
    assert new["fingerprint"] != old["fingerprint"]


@pytest.mark.parametrize("phase", ["individual", "combined"])
def test_work_changes_still_rejected_before_history_write(example, monkeypatch, phase):
    client, body, a, _b = example
    orig = orca_api._execute

    def changed(tree, copy, source, *args):
        outcome = orig(tree, copy, source, *args)
        if (phase == "individual" and tree["id"] == body["trees"][0]) or (
            phase == "combined" and tree["id"] == "combined"
        ):
            (a / "changed_during_run").write_text("changed")
        return outcome

    monkeypatch.setattr(orca_api, "_execute", changed)
    resp = client.post(BASE + "/check", headers=LOCAL, json=body)
    assert resp.status_code == 409
    assert a.name in resp.text and str(a.parent) not in resp.text
    assert "changed_during_run" not in resp.text and _b.name not in resp.text
    assert ("개별 검증" if phase == "individual" else "통합 검증") in resp.text
    assert not project_api.current
    assert not any(
        r["repo"] == body["repo"] for r in client.get(BASE).json()["history"]
    )


def test_missing_tests_keep_human_readable_labels_and_failures_first(monkeypatch):
    tree = {"id": "test", "engine": "vitest", "name": "demo", "files": []}
    tests = [
        {"id": "a923", "file": "sync.test.ts", "name": "undo", "status": "passed"},
    ]
    monkeypatch.setattr(
        ws, "execute", lambda *args, **kwargs: {"durationMs": 1, "tests": tests}
    )
    _, labels = orca_api._execute(tree, Path("."), Path("."))
    tests[:] = [
        {"id": str(i), "file": "file.ts", "name": f"skipped-{i}", "status": "skipped"}
        for i in range(32)
    ] + [{"id": "b924", "file": "sync.test.ts", "name": "redo", "status": "failed"}]
    item, _ = orca_api._execute(tree, Path("."), Path("."), labels)
    assert item["status"] == "fail"
    assert item["failed"] == 1 and item["skipped"] == 32
    assert item["failures"][0] == "sync.test.ts · redo · 실패"
    assert "누락 · sync.test.ts · undo" in item["failures"]
    assert "a923" not in str(item)
