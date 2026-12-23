"""Integration checks with a fresh registration, the real runner and PostgreSQL."""

import secrets
import subprocess
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql

import flow
import flow_retro
import orca_api
import project_api
import proofnode
import review
import workspace as ws

TASKS = "/api/flow/tasks"
PASS = "import unittest\nclass Price(unittest.TestCase):\n def test_discount(self): self.assertEqual(4-1,3)\n"
FAIL = PASS.replace("4-1", "4+1")


@pytest.fixture
def private_db(monkeypatch):
    # A task-list poll also settles completed jobs. Never poll a developer's jobs.
    schema = sql.Identifier("flow_test_" + secrets.token_hex(8))
    connect = review.connect

    def temporary():
        db = connect()
        db.execute(sql.SQL("SET search_path TO {}").format(schema))
        db.commit()
        return db

    with connect() as admin:
        admin.autocommit = True
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            monkeypatch.setattr(review, "connect", temporary)
            yield
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


@pytest.fixture
def harness(tmp_path, monkeypatch, private_db):
    ws.initialize()
    flow.init()
    app = FastAPI()
    app.include_router(flow.api)
    monkeypatch.setattr(
        review,
        "advise",
        lambda payload, expected: {"choice": None, "model": None, "accepted": False},
    )
    root = tmp_path / "testproject"
    root.mkdir()
    test = root / "test_math.py"
    test.write_text(PASS)
    key = ws.enroll(str(root), "테스트", "unittest")
    try:
        with TestClient(app) as client:
            yield client, key, test
    finally:
        ws.forget(key)


def wait_for(client, number):
    for _ in range(150):
        row = next(x for x in client.get(TASKS).json()["tasks"] if x["id"] == number)
        if row["status"] != "checking":
            return row
        time.sleep(0.05)
    pytest.fail("job timeout")


def test_actual_retry_approval_and_stale_checks(harness, monkeypatch):
    client, key, test = harness
    number = client.post(
        TASKS, json={"project": key, "label": "결제 검증", "status": "working"}
    ).json()["id"]
    route = f"{TASKS}/{number}"
    assert client.post(route + "/approve").status_code == 409
    test.write_text(FAIL)
    assert client.post(route + "/check").json()["job"]
    row = wait_for(client, number)
    assert row["status"] == "failed" and row["verdict"] == "block"
    assert ws.get_run(key, row["run"])["counts"]["failed"] == 1
    assert client.post(route + "/approve").status_code == 409
    test.write_text(PASS)
    job = client.post(route + "/check").json()["job"]
    # Emulate restart: the in-memory job is gone but the report survived.
    for _ in range(150):
        if job in project_api.done:
            break
        time.sleep(0.05)
    monkeypatch.delitem(project_api.done, job)
    row = wait_for(client, number)
    assert row["status"] == "review" and row["attempts"] == 2
    test.write_text(FAIL)
    assert client.post(route + "/approve").status_code == 409
    test.write_text(PASS)
    assert client.post(route + "/check").status_code == 200
    assert wait_for(client, number)["status"] == "review"
    assert (
        client.post(
            route, json={"notes": "재검증 완료", "tokens": 341, "costUsd": 0.007}
        ).status_code
        == 200
    )
    assert client.post(route + "/approve").status_code == 200
    row = wait_for(client, number)
    assert (
        row["status"] == "approved" and row["costUsd"] == 0.007 and row["tokens"] == 341
    )
    assert client.post(route, json={"files": ["model.py"]}).status_code == 200
    row = wait_for(client, number)
    assert row["status"] == "working" and row["run"] is None
    assert client.post(route + "/delete").status_code == 200
    assert client.post(route + "/approve").status_code == 404


def test_edit_while_runner_uses_copy_needs_new_check(harness, monkeypatch):
    client, key, test = harness
    task = client.post(TASKS, json={"project": key, "label": "입력 검증"}).json()["id"]
    route = f"{TASKS}/{task}"
    execute = ws.execute

    def edit_original(root, engine, source, *args, **kwargs):
        assert source == test.parent and root != source
        test.write_text(FAIL)
        return execute(root, engine, source, *args, **kwargs)

    monkeypatch.setattr(ws, "execute", edit_original)
    client.post(route + "/check").raise_for_status()
    result = wait_for(client, task)
    assert result["verdict"] == "pass"  # The isolated copy still passed.
    assert result["status"] == "failed" and "다시 검증" in result["error"]
    assert client.post(route + "/approve").status_code == 409


@pytest.mark.parametrize(
    ("raw", "category"),
    [
        (
            "AssertionError: expected 1 to be 2\n    at runWithTimeout",
            "assertion failure",
        ),
        ("Error: Test timed out in 5000ms", "test timeout"),
        ("Error: Cannot find module 'unknown'", "module import error"),
        ("TypeError: value is not a function", "type error"),
        ("ReferenceError: message is not defined", "reference error"),
        ("Error: Snapshot mismatch", "snapshot mismatch"),
    ],
)
def test_retro_understands_sanitized_node_reports(raw, category):
    message = proofnode._diagnosis(raw)
    assert flow_retro.category(message, False) == category
    assert flow_retro.category(message, True) == "unstable test results"


def test_overlap_is_scoped_and_no_client_supplied_evidence(harness, tmp_path):
    client, key, _ = harness
    body = {"project": key, "label": "review", "files": ["ui.ts", "ui.ts"]}
    for bad in (
        {"status": "approved"},
        {"run": 1},
        {"files": ["../other.py"]},
        {"files": [".env.local"]},
        {"files": ["/tmp/file"]},
        {"tokens": -1},
        {"job": "fake"},
        {"costUsd": -1},
        {"label": "  "},
    ):
        assert client.post(TASKS, json=body | bad).status_code == 422
    one = client.post(TASKS, json=body).json()["id"]
    two = client.post(TASKS, json=body).json()["id"]
    sibling = tmp_path / "sibling"
    sibling.mkdir()
    (sibling / "test_sibling.py").write_text(PASS)
    different = ws.enroll(str(sibling), "other", "unittest")
    try:
        client.post(TASKS, json=body | {"project": different}).raise_for_status()
        matches = [
            row for row in client.get(TASKS).json()["overlaps"] if one in row["tasks"]
        ]
        assert len(matches) == 1 and set(matches[0]["tasks"]) == {one, two}
        assert (
            client.post(f"{TASKS}/{one}", json={"project": different}).status_code
            == 422
        )
    finally:
        ws.forget(different)


def test_orca_rename_overlaps_an_edit_of_the_original_path(private_db, tmp_path):
    ws.initialize()
    flow.init()
    orca_api.init()
    main, other = tmp_path / "main", tmp_path / "other"
    main.mkdir()

    def git(*args):
        subprocess.run(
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
            cwd=main,
            check=True,
        )

    git("init", "-q", "-b", "main")
    (main / "app").mkdir()
    (main / "app/test_sync.py").write_text(PASS)
    git("add", "app")
    git("commit", "-qm", "base")
    git("worktree", "add", "-q", "-b", "other", str(other))
    git("mv", "app/test_sync.py", "app/test_retry.py")
    (other / "app/test_sync.py").write_text(FAIL)
    ids = []
    for tree in (main, other):
        key = orca_api.connect(
            orca_api.Connect(folder=str(tree / "app"), engine="unittest")
        )["id"]
        ids.append(flow.create(flow.New(project=key, label=tree.name))["id"])
    listing = flow.tasks()
    assert len(listing["overlaps"]) == 1
    overlap = listing["overlaps"][0]
    assert overlap["file"] == "test_sync.py" and set(overlap["tasks"]) == set(ids)
    assert set(flow.one(ids[0])["files"]) == {"test_retry.py", "test_sync.py"}


def test_retro_compares_periods_and_retains_failure_evidence(harness):
    client, key, test = harness
    route = f"/api/flow/retro/{key}?days="
    assert client.get(route + "0").status_code == 422
    assert client.get(route + "91").status_code == 422
    assert client.get(route + "7").json()["passRate"] is None
    old = ws.run_once(key)
    with review.connect() as db:
        db.execute(
            "UPDATE proof_runs SET started=now()-interval '8 day' WHERE id=%s",
            (old["id"],),
        )
    test.write_text(FAIL)
    ws.run_once(key)
    last = ws.run_once(key)
    data = client.get(route + "7").json()
    assert data["total"] == data["block"] == 2 and data["previous"]["passRate"] == 100
    assert data["failures"][0]["count"] == 2 and not data["failures"][0]["resolved"]
    assert data["failures"][0]["latestRun"] == last["id"]
    assert data["failures"][0]["reason"] and data["failures"][0]["hint"]
    assert (
        "test_math" not in data["markdown"] and "test_discount" not in data["markdown"]
    )
    test.write_text(PASS)
    latest = ws.run_once(key)
    data = client.get(route + "7").json()
    assert data["trend"][-1]["id"] == latest["id"]
    assert data["passRate"] == 33.3 and data["failures"][0]["resolved"]
    assert client.get(route + "30").json()["total"] == 4


def test_automatic_scope_refresh_and_busy_mutations(harness, monkeypatch):
    client, key, _ = harness
    changed = ["first.py"]
    monkeypatch.setattr(
        flow,
        "_source",
        lambda k: (
            ws.resolve(k)[0],
            {"branch": "feature", "changes": [{"path": name} for name in changed]},
            k,
        ),
    )
    number = client.post(TASKS, json={"project": key, "label": "자동 범위"}).json()[
        "id"
    ]
    row = wait_for(client, number)
    assert row["autoFiles"] and row["files"] == ["first.py"]
    changed.append("second.py")
    monkeypatch.setattr(project_api, "launch", lambda k, trigger: {"job": "pending"})
    monkeypatch.setattr(project_api, "progress", lambda job: {"step": "대기 중"})
    client.post(f"{TASKS}/{number}/check").raise_for_status()
    row = next(r for r in client.get(TASKS).json()["tasks"] if r["id"] == number)
    assert row["files"] == changed and row["step"] == "대기 중"
    for suffix in ("", "/check", "/delete", "/approve"):
        assert client.post(f"{TASKS}/{number}{suffix}", json={}).status_code == 409


def test_cli_reporting_and_review(harness, monkeypatch, capsys):
    import json

    import flow_cli

    client, key, _ = harness
    monkeypatch.setattr(flow_cli.cli, "find", lambda project: "/" + key)

    def request(path, body=None):
        url = "/api/flow/" + path
        response = client.post(url, json=body) if body is not None else client.get(url)
        response.raise_for_status()
        return response.json()

    monkeypatch.setattr(flow_cli, "request", request)
    assert (
        flow_cli.main(["add", ".", "검증", "--role", "Codex", "--file", "test_math.py"])
        == 0
    )
    number = str(json.loads(capsys.readouterr().out)["id"])
    assert (
        flow_cli.main(["update", number, "--tokens", "434", "--cost-usd", "0.01"]) == 0
    )
    capsys.readouterr()
    assert flow_cli.main(["check", number]) == 0
    row = json.loads(capsys.readouterr().out)
    assert row["tokens"] == 434 and row["costUsd"] == 0.01 and row["status"] == "review"
    assert flow_cli.main(["retro", ".", "--days", "15"]) == 0
    assert "15일" in capsys.readouterr().out


def test_failure_needs_matching_pass_and_error_has_no_duration(harness):
    client, key, test = harness
    test.write_text(FAIL)
    failed = ws.run_once(key)
    base = {k: v for k, v in failed.items() if k not in ("id", "created")}
    base["durationMs"] = 200

    def record(verdict, status, ref="worktree", unstable=False):
        rows = (
            [dict(base["tests"][0], status=status, unstable=unstable)] if status else []
        )
        report = dict(
            base,
            tests=rows,
            verdict=verdict,
            ref=ref,
            unstable=int(unstable),
            counts={"failed": int(status == "failed")},
            durationMs=200 if status else 0,
        )
        return ws.save(key, report)

    record("block", "failed", unstable=True)
    record("pass", "passed", "HEAD")
    record("review", "skipped")
    record("error", None)
    data = client.get(f"/api/flow/retro/{key}").json()
    assert data["error"] == data["pass"] == data["review"] == 1
    assert data["passRate"] == 20 and data["medianMs"] == 200
    assert len(data["failures"]) == 1
    assert data["failures"][0]["unstable"] and not data["failures"][0]["resolved"]


def test_insight_sends_only_aggregate_evidence(harness, monkeypatch):
    import json

    import flow_insight

    client, key, test = harness
    route = f"/api/flow/retro/{key}/insight?days=7"
    sent = []

    def select(payload):
        sent.append(payload)
        return "cause"

    monkeypatch.setattr(flow_insight, "_rank", select)
    assert client.post(route, json={}).json()["model"] is None
    assert not sent
    test.write_text(FAIL)
    failed = ws.run_once(key)
    failed["tests"][0]["message"] = "AssertionError: do not send raw logs"
    ws.save(key, failed)
    reply = client.post(route, json={}).json()
    assert reply["model"] == flow_insight.MODEL and "2회" in reply["text"]
    assert reply["elapsedMs"] >= 0
    payload = json.dumps(sent)
    assert "assertion failure" in payload
    for secret in (key, "test_discount", "test_math", "raw logs", "AssertionError"):
        assert secret not in payload
    monkeypatch.setattr(flow_insight, "_rank", lambda payload: "not_a_candidate")
    assert client.post(route, json={}).json()["model"] is None
    with ws._ranking_lock:
        assert client.post(route, json={}).status_code == 409


def test_offline_advisor_handles_timeouts(tmp_path, monkeypatch):
    import subprocess

    import flow_insight

    monkeypatch.setattr(ws, "BASE", tmp_path)
    assert flow_insight._rank({}) is None
    for filename in ("advisor/.venv/bin/python", "advisor/weights/model.safetensors"):
        path = tmp_path / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    def timeout(command, **kwargs):
        assert kwargs["timeout"] == 30
        assert kwargs["env"]["HF_HUB_OFFLINE"] == "1"
        assert "DATABASE_URL" not in kwargs["env"]
        raise subprocess.TimeoutExpired(command, 30)

    monkeypatch.setattr(flow_insight.subprocess, "run", timeout)
    assert flow_insight._rank({}) is None


def test_revision_detects_deletions_and_outdated_edits(harness):
    client, key, _ = harness
    number = client.post(TASKS, json={"project": key, "label": "입력 확인"}).json()[
        "id"
    ]
    url = f"{TASKS}/{number}"
    revision = client.get(TASKS).json()["revision"]
    assert client.get(TASKS, params={"since": revision}).json() == {
        "revision": revision,
        "unchanged": True,
    }
    original = client.get(url).json()
    assert "scope" not in original and "fingerprint" not in original
    guard = {"expectedUpdated": original["updated"]}
    client.post(url, json=guard | {"notes": "먼저 저장한 수정"}).raise_for_status()
    for suffix in ("", "/check", "/delete", "/approve"):
        assert client.post(url + suffix, json=guard).status_code == 409
    listing = client.get(TASKS, params={"since": revision}).json()
    assert listing["revision"] != revision
    latest = client.get(url).json()
    assert latest["notes"] == "먼저 저장한 수정"
    client.post(
        url + "/delete", json={"expectedUpdated": latest["updated"]}
    ).raise_for_status()
    assert client.get(url).status_code == 404
    assert (
        client.get(TASKS, params={"since": listing["revision"]}).json()["revision"]
        != listing["revision"]
    )


def test_parallel_projects_can_progress_during_scan_and_test(
    harness, tmp_path, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    client, key, test = harness
    sibling = tmp_path / "independent"
    sibling.mkdir()
    (sibling / "test_sibling.py").write_text(PASS)
    other = ws.enroll(str(sibling), "두 번째", "unittest")
    entered, release, executing, complete = [threading.Event() for _ in range(4)]
    original = flow.snapshots.fingerprint
    run = ws.execute

    def paused(root):
        if root == test.parent and not entered.is_set():
            entered.set()
            assert release.wait(10)
        return original(root)

    def paused_test(root, engine, source, *args, **kwargs):
        if source == test.parent:
            executing.set()
            assert complete.wait(10)
        return run(root, engine, source, *args, **kwargs)

    monkeypatch.setattr(flow.snapshots, "fingerprint", paused)
    monkeypatch.setattr(ws, "execute", paused_test)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            first, second, third = [
                client.post(TASKS, json={"project": k, "label": "검증"}).json()["id"]
                for k in (key, key, other)
            ]
            future = pool.submit(client.post, f"{TASKS}/{first}/check")
            try:
                assert entered.wait(4)
                edit = pool.submit(
                    client.post, f"{TASKS}/{third}", json={"notes": "동시 편집"}
                )
                edit.result(timeout=3).raise_for_status()
                assert client.post(f"{TASKS}/{first}/delete").status_code == 409
                release.set()
                future.result(timeout=4).raise_for_status()
                assert executing.wait(4)
                revision = client.get(TASKS).json()["revision"]
                assert (
                    revision
                    and client.get(TASKS, params={"since": revision}).json()[
                        "unchanged"
                    ]
                )
                with project_api._state:
                    project_api.current[key]["step"] = "상태 변경 확인"
                assert (
                    client.get(TASKS, params={"since": revision}).json()["revision"]
                    != revision
                )
                assert client.post(f"{TASKS}/{second}/check").status_code == 409
                client.post(f"{TASKS}/{third}/check").raise_for_status()
                assert wait_for(client, third)["status"] == "review"
                assert client.get(f"{TASKS}/{first}").json()["status"] == "checking"
            finally:
                release.set()
                complete.set()
            assert wait_for(client, first)["status"] == "review"
            assert client.get(f"{TASKS}/{second}").json()["attempts"] == 0
    finally:
        ws.forget(other)


def test_interrupted_job_retry_and_later_failed_run_invalidate_approval(harness):
    client, key, _ = harness
    number = client.post(TASKS, json={"project": key, "label": "재시도"}).json()["id"]
    url = f"{TASKS}/{number}"
    with review.connect() as db:
        db.execute(
            "UPDATE proof_flow_tasks SET status='checking',attempts=1,job='interrupted' WHERE id=%s",
            (number,),
        )
    orphan = client.get(url).json()
    assert orphan["status"] == "failed" and orphan["error"] and orphan["run"] is None
    client.post(
        url + "/check", json={"expectedUpdated": orphan["updated"]}
    ).raise_for_status()
    passed = wait_for(client, number)
    assert passed["attempts"] == 2 and passed["status"] == "review"
    report = ws.get_run(key, passed["run"])
    ws.save(key, dict(report, verdict="block", trigger="manual"))
    assert (
        client.post(
            url + "/approve", json={"expectedUpdated": passed["updated"]}
        ).status_code
        == 409
    )
    stale = client.get(url).json()
    assert stale["status"] == "failed" and "다시 검증" in stale["error"]
    client.post(url + "/check").raise_for_status()
    assert wait_for(client, number)["status"] == "review"
    client.post(url + "/approve").raise_for_status()


def test_retro_failures_do_not_resolve_across_branches(harness):
    client, key, test = harness
    test.write_text(FAIL)
    first = ws.run_once(key)
    first["source"]["branch"] = "feat/retry"
    ws.save(key, first)
    test.write_text(PASS)
    passed = ws.run_once(key)
    passed["source"]["branch"] = "main"
    ws.save(key, passed)
    data = client.get(f"/api/flow/retro/{key}").json()
    assert [f["branch"] for f in data["failures"]] == ["feat/retry", None]
    assert not data["failures"][0]["resolved"] and data["failures"][1]["resolved"]
    assert "feat/retry" not in data["markdown"]


def test_cli_auto_files_guards_and_invalid_values(monkeypatch):
    import flow_cli

    sent = []

    def call(url, body=None):
        sent.append((url, body))
        return {}

    monkeypatch.setattr(flow_cli, "request", call)
    flow_cli.main(["show", "17"])
    flow_cli.main(
        ["update", "17", "--auto-files", "--if-updated", "2026-01-03T12:00:00Z"]
    )
    assert sent == [
        ("tasks/17", None),
        ("tasks/17", {"files": [], "expectedUpdated": "2026-01-03T12:00:00Z"}),
    ]
    for args in (
        ["check", "-1"],
        ["update", "1", "--tokens", "-1"],
        ["update", "1", "--cost-usd", "nan"],
        ["update", "1", "--file", "f.py", "--auto-files"],
        ["retro", ".", "--days", "120"],
    ):
        with pytest.raises(SystemExit) as exc:
            flow_cli.main(args)
        assert exc.value.code == 2
    assert len(sent) == 2


def test_cli_check_accepts_revision_guard(monkeypatch, capsys):
    import flow_cli

    calls = []

    def request(path, body=None):
        calls.append((path, body))
        return {"job": "test", "status": "review", "verdict": "pass"}

    monkeypatch.setattr(flow_cli, "request", request)
    revision = "2026-01-03T12:00:00Z"
    assert flow_cli.main(["check", "12", "--if-updated", revision]) == 0
    assert calls == [
        ("tasks/12/check", {"expectedUpdated": revision}),
        ("tasks/12", None),
    ]
