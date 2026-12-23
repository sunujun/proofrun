"""Use a disposable schema. Unit and API tests need no MLX download or network."""

import secrets
import time
from threading import Event

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

import lab
import lab_engine as engine
import review
import workspace

URL = "/api/lab"
CASE = {
    "title": "알림 설정",
    "failed": False,
    "js": 5,
    "latency": 5.01,
    "expected": "latency",
}


def test_eval_inputs_disjoint_and_unlabeled():
    examples = list(engine.seeds())
    assert len(examples) == len({e[0] for e in examples}) == 100
    assert all(sum(e[-1] == k for e in examples) == 25 for k in engine.LABELS)
    training = {
        v
        for examples_for_label in engine._TRAINING.values()
        for v in examples_for_label
    }
    assert not training.intersection(e[2:5] for e in examples)
    masked = engine.inference_input({**CASE, "expected": "bundle", "id": 18})
    assert set(masked) == {"title", "failed", "js", "latency"}
    for model in ("rules", "centroid"):
        assert engine.classify(model, masked) == engine.predict(model, CASE)["choice"]
    assert engine.classify("rules", masked) == "latency"
    assert engine.classify("rules", {**masked, "latency": 5}) == "confirm"
    assert engine.classify("rules", {**masked, "js": 5.01}) == "bundle"
    assert engine.classify("rules", {**masked, "failed": True}) == "correctness"


def test_metrics_use_reference_rows_and_predicted_columns():
    cases = [
        {"id": i, "expected": key}
        for i, key in enumerate(("confirm", "confirm", "bundle"))
    ]
    outputs = [
        {"id": i, "choice": key, "ms": 0.25, "tokens": 30}
        for i, key in enumerate(("confirm", "latency", "confirm"))
    ]
    score = engine.evaluate("qwen", cases, outputs)
    assert score["accuracy"] == 33.33 and score["macroF1"] == 16.67
    assert score["confusion"]["bundle"]["confirm"] == 1
    assert score["confusion"]["confirm"]["bundle"] == 0
    assert score["tokens"] == 90 and score["totalMs"] == 0.75
    assert score["classes"][-1] == {
        "id": "confirm",
        "f1": 50,
        "precision": 50,
        "recall": 50,
        "predicted": 2,
        "support": 2,
    }
    with pytest.raises(ValueError):
        engine.evaluate("rules", cases, outputs[::-1])


@pytest.fixture
def client(monkeypatch):
    connect = review.connect
    schema = sql.Identifier("lab_test_" + secrets.token_hex(8))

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
            monkeypatch.setattr(lab, "LOCK", secrets.randbits(60))
            review.initialize()
            workspace.initialize()
            lab.init()
            app = FastAPI()
            app.include_router(lab.api)
            with TestClient(app) as c:
                yield c
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def wait(client, number):
    for _ in range(120):
        run = client.get(f"{URL}/runs/{number}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    pytest.fail("batch timeout")


def test_custom_history_relabel_and_validation(client):
    batch = {"models": ["rules", "centroid"], "scope": "custom"}
    assert client.post(URL + "/run", json=batch).status_code == 422
    for bad in [
        {"title": " "},
        {"failed": "true"},
        {"js": -101},
        {"expected": "other"},
    ]:
        assert client.post(URL + "/cases", json={**CASE, **bad}).status_code == 422
    seq = client.post(URL + "/cases", json=CASE).json()["id"]
    number = client.post(URL + "/run", json=batch).json()["id"]
    run = wait(client, number)
    assert run["progress"] == run["total"] == 2 and run["status"] == "done"
    assert run["results"][0]["accuracy"] == 100
    assert client.post(f"{URL}/cases/{seq}", json={"expected": "confirm"}).is_success
    lab.init()
    assert client.get(URL).json()["cases"][-1]["expected"] == "confirm"
    repeat = wait(client, client.post(URL + "/run", json=batch).json()["id"])
    assert repeat["results"][0]["accuracy"] == 0
    assert client.post(f"{URL}/cases/{seq}/remove").is_success
    assert client.post(URL + "/cases/1/remove").status_code == 404
    assert len(client.get(URL).json()["cases"]) == 100
    assert client.get(f"{URL}/runs/{number}").json() == run


def test_single_batch_and_cancel(client, monkeypatch):
    batch = {"models": ["rules"], "scope": "quick"}
    entered = Event()
    resume = Event()

    def blocked(model, row):
        entered.set()
        resume.wait(4)
        return engine.predict(model, row)

    monkeypatch.setattr(lab, "predict", blocked)
    number = client.post(URL + "/run", json=batch).json()["id"]
    try:
        assert entered.wait(2)
        tick = f"{URL}/runs/{number}/progress"
        response = client.get(tick)
        assert response.json() == {
            "status": "running",
            "progress": 0,
            "canceling": False,
        }
        # Polling should never grow with snapshots, logs or predictions.
        assert len(response.content) < 100
        assert client.post(URL + "/run", json=batch).status_code == 409
        assert client.post(f"{URL}/runs/{number}/cancel").is_success
        assert client.get(tick).json()["canceling"]
    finally:
        resume.set()
    run = wait(client, number)
    assert run["status"] == "error" and "중지" in run["error"]
    assert not run["results"] and run["total"] == 12
    assert client.get(tick).json()["status"] == "error"


def test_logs_no_cached_timings_or_deleted_projects(client):
    cached = {"cached": True, "accepted": True, "model": "Qwen", "elapsedMs": 500}
    fallback = {"accepted": False, "model": None, "elapsedMs": 22}
    with review.connect() as db:
        db.execute(
            "INSERT INTO proof_projects(key,label,folder,engine,device,inode) VALUES('abc','sample','/private/dir','node',1,2)"
        )
        db.execute(
            "INSERT INTO proof_runs(project,report) VALUES('abc',%s)",
            (Jsonb({"advice": cached, "verdict": "pass"}),),
        )
        db.execute(
            "INSERT INTO fold_reports(scenario,mode,dataset,verdict,report) VALUES('large','standard',%s,'review',%s)",
            (review.DATASET, Jsonb({"advice": fallback})),
        )
    logs = {r["source"]: r for r in client.get(URL).json()["logs"]}
    assert logs["project"]["cached"] and logs["project"]["elapsedMs"] is None
    assert not logs["fold"]["accepted"] and logs["fold"]["elapsedMs"] == 22
    assert "/private" not in str(logs)
    workspace.forget("abc")
    assert client.get(URL).json()["logs"] == [logs["fold"]]


def test_progress_recovers_abandoned_worker_and_does_not_fetch_logs(
    client, monkeypatch
):
    def unused(db):
        pytest.fail("A progress or evaluation request read the recommendation log")

    monkeypatch.setattr(lab, "get_logs", unused)
    assert "logs" not in client.get(URL + "?section=eval").json()
    with review.connect() as db:
        seq = db.execute("""INSERT INTO proof_lab_runs(scope,models,snapshot,status)
            VALUES ('all','["rules"]','[]','running') RETURNING id""").fetchone()[0]
    tick = client.get(f"{URL}/runs/{seq}/progress")
    assert tick.json()["status"] == "error"
    next_run = client.post(URL + "/run", json={"models": ["rules"], "scope": "all"})
    completed = wait(client, next_run.json()["id"])
    assert completed["progress"] == 100
    assert completed["results"][0]["correct"] == 100
    assert client.get(f"{URL}/runs/{seq + 500}/progress").status_code == 404


def test_concurrent_label_changes_detect_conflict_without_overwriting(client):
    case = client.get(URL + "?section=eval").json()["cases"][0]
    target = f"{URL}/cases/{case['id']}"
    assert client.post(
        target, json={"previous": case["expected"], "expected": "latency"}
    ).is_success
    stale = client.post(
        target, json={"previous": case["expected"], "expected": "confirm"}
    )
    assert stale.status_code == 409
    assert client.get(URL + "?section=eval").json()["cases"][0]["expected"] == "latency"
    assert set(client.get(URL + "?section=logs").json()) == {"logs", "labels"}


def test_saved_evidence_has_no_fake_metrics_or_source_leakage(client):
    import orca_api

    orca_api.init()
    ref = "abcdef1234567890"
    with review.connect() as db:
        db.execute(
            "INSERT INTO proof_projects (key,label,folder,engine,device,inode) VALUES ('demo','do not infer','/local/path','vitest',1,2)"
        )
        for verdict, failed in (
            ("block", 1),
            ("pass", 0),
            ("error", 0),
            ("block", 0),
            ("review", 0),
        ):
            db.execute(
                "INSERT INTO proof_runs(project,report) VALUES ('demo',%s)",
                (
                    Jsonb(
                        {
                            "verdict": verdict,
                            "counts": {"passed": 10, "failed": failed, "skipped": 0},
                            "tests": [{"message": "private log"}],
                        }
                    ),
                ),
            )
        db.execute(
            "INSERT INTO proof_orca_checks(repo,report) VALUES ('demo',%s)",
            (
                Jsonb(
                    {
                        "id": ref,
                        "individual": [{"id": "demo"}],
                        "combined": {
                            "status": "pass",
                            "passed": 11,
                            "failed": 0,
                            "files": ["private.ts"],
                        },
                    }
                ),
            ),
        )
    inputs = [
        {"run": 1, "expected": "correctness"},
        {"run": 2, "expected": "confirm"},
        {"orca": ref, "expected": "confirm"},
    ]

    def submit(sources):
        return client.post(
            URL + "/evidence",
            json={"sources": sources, "models": ["rules", "centroid"]},
        )

    for invalid, expected_status in [
        ([inputs[0], inputs[0]], 422),
        ([{"run": 1, "expected": "bundle"}], 422),
        ([{"run": 3, "expected": "confirm"}], 422),
        ([{"run": 4, "expected": "confirm"}], 422),
        ([{"run": 5, "expected": "confirm"}], 422),
        ([{"run": 66, "expected": "confirm"}], 404),
        ([{"orca": "a" * 16, "expected": "confirm"}], 404),
        ([{"run": True, "expected": "confirm"}], 422),
        ([], 422),
    ]:
        assert submit(invalid).status_code == expected_status
    got = wait(client, submit(inputs).json()["id"])
    assert got["scope"] == "evidence" and got["status"] == "done"
    assert [r["correct"] for r in got["results"]] == [3, 3]
    assert "private" not in str(got) and "local/path" not in str(got)
    assert got["cases"][2]["orca"] == ref
    assert got["cases"][0]["run"] == 1 and got["cases"][0]["project"] == "demo"
    for i, row in enumerate(got["cases"]):
        assert engine.inference_input(row) == {
            "failed": i == 0,
            "title": "기능 검사",
            "js": None,
            "latency": None,
        }
    assert len(client.get(URL + "?section=eval").json()["cases"]) == 100
    # Deliberately invert the expected label. It must not reach classification.
    bad = wait(client, submit([{"run": 1, "expected": "confirm"}]).json()["id"])
    assert [r["correct"] for r in bad["results"]] == [0, 0]


def test_lab_cli_uses_record_ids_and_waits(monkeypatch, capsys):
    import lab_cli

    calls = []

    def fake(path, body=None):
        calls.append((path, body))
        return {
            "evidence": {"id": 12},
            "runs/12/progress": {"status": "done"},
            "runs/12": {"status": "done", "results": [], "error": None},
        }[path]

    monkeypatch.setattr(lab_cli, "request", fake)
    for bad in (
        [],
        ["--run", "0=confirm"],
        ["--run", "3=other"],
        ["--orca", "4=confirm"],
    ):
        with pytest.raises(SystemExit):
            lab_cli.main(bad)
    assert not calls
    assert (
        lab_cli.main(
            ["--run", "15=correctness", "--orca", "b" * 16 + "=confirm", "--json"]
        )
        == 0
    )
    assert calls[0] == (
        "evidence",
        {
            "sources": [
                {"run": 15, "expected": "correctness"},
                {"orca": "b" * 16, "expected": "confirm"},
            ],
            "models": ["rules", "centroid"],
        },
    )
    assert '"status": "done"' in capsys.readouterr().out
