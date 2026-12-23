"""Concurrent CLI/UI completion, branch handoff, and local evaluation regressions."""

import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from psycopg import sql

import flow
import flow_cli
import lab
import project_api
import review
import workspace as ws


@pytest.fixture
def work(tmp_path, monkeypatch):
    schema = sql.Identifier("proof_qa_" + secrets.token_hex(8))
    connect = review.connect

    def private():
        db = connect()
        db.execute(sql.SQL("SET search_path TO {}").format(schema))
        db.commit()
        return db

    with connect() as admin:
        admin.autocommit = True
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            monkeypatch.setattr(review, "connect", private)
            monkeypatch.setattr(ws, "recommend", lambda *args: {})
            ws.initialize()
            flow.init()
            root = tmp_path / "checkout"
            root.mkdir()
            subprocess.run(["git", "init", "-q", "-b", "before"], cwd=root, check=True)
            (root / "test_checkout.py").write_text(
                "import unittest\nclass SignIn(unittest.TestCase):\n def test_login(self): pass\n"
            )
            key = ws.enroll(str(root), "체크아웃", "unittest")
            number = flow.create(flow.New(project=key, label="검증"))["id"]
            yield root, key, number
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def finish_job(number):
    job = flow.check(number)["job"]
    for _ in range(250):
        if job in project_api.done:
            return job
        time.sleep(0.02)
    pytest.fail("runner did not finish")


def test_simultaneous_cli_and_ui_agree_on_completion(work, monkeypatch):
    _, _, number = work
    finish_job(number)
    barrier = Barrier(2)
    progress = project_api.progress

    def simultaneous(job):
        result = progress(job)
        barrier.wait(5)
        return result

    monkeypatch.setattr(project_api, "progress", simultaneous)
    with ThreadPoolExecutor(max_workers=2) as pool:
        cli = pool.submit(flow.one, number)
        web = pool.submit(flow.tasks)
        rows = [cli.result(), web.result()["tasks"][0]]
    assert [r["status"] for r in rows] == ["review", "review"]
    assert rows[0]["run"] == rows[1]["run"]
    assert rows[0]["updated"] == rows[1]["updated"]


def test_branch_switch_before_runner_snapshot_cannot_approve(work, monkeypatch):
    root, key, number = work
    launch = project_api.launch

    def switch(*args, **kwargs):
        subprocess.run(
            ["git", "symbolic-ref", "HEAD", "refs/heads/after"], cwd=root, check=True
        )
        return launch(*args, **kwargs)

    monkeypatch.setattr(project_api, "launch", switch)
    finish_job(number)
    row = flow.one(number)
    assert row["branch"] == "before"
    assert ws.get_run(key, row["run"])["source"]["branch"] == "after"
    with pytest.raises(flow.HTTPException) as exc:
        flow.approve(number)
    assert exc.value.status_code == 409
    assert row["status"] == "failed" and "브랜치" in row["error"]
    monkeypatch.setattr(project_api, "launch", launch)
    finish_job(number)
    assert flow.one(number)["branch"] == "after"
    assert flow.approve(number) == {"id": number}


def test_cli_does_not_report_success_when_passed_run_is_invalid(monkeypatch):
    result = {
        "job": "abc",
        "verdict": "pass",
        "status": "failed",
        "error": "다시 검증하세요.",
    }
    monkeypatch.setattr(flow_cli, "request", lambda *args: result)
    assert flow_cli.main(["check", "1"]) == 3


def test_incomplete_local_model_response_can_be_canceled():
    # The model may hang while producing a response. Readable does not mean
    # readline() will return a full line or respect the caller's timeout.
    proc = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-c",
            'import sys,time;sys.stdin.readline();sys.stdout.write("{");time.sleep(2)',
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    )
    try:
        with pytest.raises(lab.Canceled):
            lab._infer(
                proc,
                "qwen",
                {"title": "검증", "failed": False, "js": 0, "latency": 0},
                lambda: True,
            )
    finally:
        proc.kill()
        proc.wait()
        proc.stdin.close()
        proc.stdout.close()


def test_logs_are_the_latest_100_recommendations_in_stable_order(work):
    _, key, _ = work
    review.initialize()
    with review.connect() as db:
        # A bulk import may give many reports the very same started time.
        db.execute(
            """INSERT INTO proof_runs(project,report)
            SELECT %s, jsonb_build_object('verdict','pass','advice',
            jsonb_build_object('action',n::text)) FROM generate_series(1,150) n""",
            (key,),
        )
        db.execute(
            """INSERT INTO proof_runs(project,report)
            SELECT %s,'{"verdict":"error"}' FROM generate_series(1,120) n""",
            (key,),
        )
        db.execute(
            """INSERT INTO fold_reports(scenario,mode,dataset,verdict,report,created)
            VALUES('large','standard',%s,'pass','{"label":"Example","advice":{"action":"Fold"}}',now()+interval '1 second')""",
            (review.DATASET,),
        )
        logs = lab.get_logs(db)
        assert len(logs) == 100
        assert logs[0]["label"] == "Example"
        assert [row["action"] for row in logs] == [
            "Fold",
            *map(str, range(150, 51, -1)),
        ]
