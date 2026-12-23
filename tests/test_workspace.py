"""Integration checks using fresh project IDs in a running local test database."""

import pytest
from fastapi.testclient import TestClient

import review
import server
import workspace as ws


@pytest.fixture
def registered(tmp_path, monkeypatch):
    root = tmp_path / "app"
    root.mkdir()
    (root / "test_math.py").write_text(
        "import unittest\nclass Basket(unittest.TestCase):\n def test_discount(self): self.assertEqual(4-1,3)\n"
    )
    ws.initialize()
    project = ws.enroll(str(root), "임시 프로젝트", "unittest")
    monkeypatch.setattr(
        review,
        "advise",
        lambda payload, expected: {"choice": None, "model": None, "accepted": False},
    )
    try:
        yield root, project
    finally:
        ws.forget(project)


def test_registration_replacement(registered, tmp_path):
    root, key = registered
    assert ws.enroll(str(root), "new", "unittest") == key
    assert ws.details(key)["label"] == "new"
    root.rename(tmp_path / "original")
    root.mkdir()
    with pytest.raises(ws.Invalid, match="교체"):
        ws.resolve(key)
    with pytest.raises(ws.Invalid, match="교체"):
        ws.enroll(str(root), "other", "unittest")


def test_decline_missing_project_unsafe_scope_or_ref(registered):
    _, key = registered
    with pytest.raises(ws.Invalid):
        ws.directory("..")
    with pytest.raises(ws.Invalid):
        ws.run_once(key, "HEAD")
    with pytest.raises(ws.Invalid):
        ws.run_once(key, "bogus")
    assert not ws.history(key)


def test_compare_against_failed_then_repaired(registered):
    root, key = registered
    test = root / "test_math.py"
    original = test.read_text()
    test.write_text(original.replace("4-1", "4+1"))
    failed = ws.run_once(key)
    assert failed["verdict"] == "block"
    ws.set_baseline(key, failed["id"])
    test.write_text(original)
    passed = ws.run_once(key, repeat=2)
    assert passed["verdict"] == "pass"
    assert passed["delta"]["fixed"] == 1
    assert passed["tests"][0]["trace"] == ["passed", "passed"]
    ws.set_baseline(key, passed["id"])
    test.write_text(original.replace("test_discount", "test_renamed"))
    changed = ws.run_once(key)
    assert changed["verdict"] == "review"
    assert changed["delta"]["removed"] == changed["delta"]["added"] == 1
    assert len(ws.history(key)) == 3
    assert ws.enroll(str(root), "another", "pytest") == key
    assert ws.resolve(key)[1]["baseline"] is None
    with pytest.raises(ws.Invalid):
        ws.set_baseline(key, changed["id"])


def test_copy_race_never_passes(registered, monkeypatch):
    _, key = registered
    monkeypatch.setattr(ws.snapshots, "fingerprint", lambda root: "different")
    error = ws.run_once(key)
    assert error["verdict"] == "error"
    assert not error["tests"]
    assert "바뀌었습니다" in error["error"]
    with pytest.raises(ws.Invalid):
        ws.set_baseline(key, error["id"])


def test_project_routes_guarded_and_scoped(registered):
    root, key = registered
    p = "/api/projects"
    prefix = p + "/" + key
    headers = {"x-proofrun": "local"}
    with TestClient(server.app) as c:
        assert c.post(p, json={"folder": str(root)}).status_code == 403
        assert c.post(p, headers=headers, json={"folder": str(root)}).status_code == 422
        assert (
            c.post(
                p,
                headers={**headers, "Origin": "https://example.com"},
                json={"folder": str(root), "trusted": True},
            ).status_code
            == 403
        )
        for invalid in (
            {"repeat": 0},
            {"repeat": 6},
            {"repeat": True},
            {"ref": "main"},
            {"cmd": "other"},
        ):
            assert (
                c.post(prefix + "/run", headers=headers, json=invalid).status_code
                == 422
            )
        assert c.get(prefix).json()["source"]["git"] is False
        assert (
            c.post(
                prefix + "/locale",
                headers=headers,
                json={"base": "../x.json", "target": "../y.json"},
            ).status_code
            == 400
        )
        assert (
            c.post(
                prefix + "/perf",
                headers=headers,
                json={"label": "test", "unit": "ms", "raw": "broken"},
            ).status_code
            == 400
        )
        data = c.get(prefix + "/perf").json()
        assert not data["history"]
        for save in [False, True]:
            r = c.post(
                prefix + "/perf",
                headers=headers,
                json={
                    "label": "test",
                    "unit": "ms",
                    "raw": data["example"],
                    "save": save,
                },
            ).json()
            assert ("id" in r) == save
            assert "values" not in r["outcome"]["before"]
        assert len(c.get(prefix + "/perf").json()["history"]) == 1
        saved = ws.run_once(key)
        args = {"number": saved["id"], "kind": "agent"}
        assert c.post(p + "/none/draft", headers=headers, json=args).status_code == 400
        generated = c.post(prefix + "/draft", headers=headers, json=args).json()["text"]
        assert "test_discount" not in generated and str(root) not in generated
        assert c.post(
            prefix + "/baseline", headers=headers, json={"number": saved["id"]}
        ).is_success
        assert c.post(
            prefix + "/watch", headers=headers, json={"enabled": True}
        ).is_success
        assert key in c.get(p).json()["watching"]
        assert c.post(
            p,
            headers=headers,
            json={"folder": str(root), "engine": "unittest", "trusted": True},
        ).is_success
        assert key not in c.get(p).json()["watching"]


def test_model_cache_keeps_evidence_and_verdict_fresh(monkeypatch):
    decisions = []

    def advisor(payload, expected):
        decisions.append(expected)
        return {"model": "model", "choice": expected, "accepted": True}

    monkeypatch.setattr(ws, "_rankings", {})
    monkeypatch.setattr(review, "advise", advisor)
    counts = {"failed": 0, "skipped": 0}
    first = ws.recommend(counts, None)
    repeated = ws.recommend(counts, None, 3)
    assert not first["cached"] and first["accepted"]
    assert (
        repeated["cached"] and not repeated["accepted"] and "3회" in repeated["action"]
    )
    assert ws.recommend(counts, None)["accepted"]
    lost = ws.recommend(counts, {"removed": 7})
    assert not lost["accepted"] and "7건" in lost["action"]
    failed = ws.recommend({"failed": 4, "skipped": 0}, None)
    assert not failed["cached"] and "4건" in failed["action"]
    assert decisions == ["confirm", "correctness"]


def test_changes_counts_all_transitions_once():
    states = ("passed", "failed", "skipped")
    pairs = [(a, b) for a in states for b in states]
    previous = [{"id": str(i), "status": a} for i, (a, _) in enumerate(pairs)]
    current = [{"id": str(i), "status": b} for i, (_, b) in enumerate(pairs)]
    assert ws.changes(previous, current) == {
        "added": 0,
        "removed": 0,
        "regressed": 2,
        "fixed": 1,
        "other": 3,
    }
    assert not any(ws.changes(previous, previous).values())


def test_navigation_migrates_existing_reports_and_keeps_task_links(monkeypatch):
    """Recreate the old schema inside a disposable transaction, never in public."""
    import secrets
    from contextlib import nullcontext

    from psycopg import sql

    import flow

    with review.connect() as db, db.transaction(force_rollback=True):
        schema = sql.Identifier("history_" + secrets.token_hex(6))
        db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        db.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
        monkeypatch.setattr(review, "connect", lambda: nullcontext(db))
        db.execute("""
            CREATE TABLE proof_projects(
                key text PRIMARY KEY,label text,folder text,engine text,baseline bigint,
                created timestamptz DEFAULT now()
            );
            CREATE TABLE proof_runs(
                id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project text REFERENCES proof_projects(key) ON DELETE CASCADE,
                started timestamptz NOT NULL DEFAULT now(),report jsonb NOT NULL
            );
            INSERT INTO proof_projects(key,label,folder,engine) VALUES('old','example','/example','unittest');
        """)
        fields = {
            "verdict": "pass",
            "ref": "worktree",
            "counts": {"total": 2500, "passed": 2500},
            "engine": "unittest",
            "durationMs": 178.5,
            "trigger": "agent:1:1",
            "repeat": 3,
        }
        original = ws.save(
            "old",
            {
                **fields,
                "source": {"branch": "topic"},
                "tests": [
                    {"name": f"case-{i}", "status": "passed"} for i in range(2500)
                ],
            },
        )
        flow.init()
        db.execute(
            """INSERT INTO proof_flow_tasks (project,label,role,notes,status,files,scope,run)
            VALUES('old','test','agent','','approved','{}','old',%s)""",
            (original["id"],),
        )
        for _ in range(2):
            ws.initialize()
            flow.init()
        assert ws.history("old") == [
            dict(fields, id=original["id"], created=original["created"])
        ]
        assert ws.get_run("old", original["id"]) == original
        assert ws.projects()[0]["latest"] == original["id"]
        assert db.execute("SELECT run,verdict FROM proof_flow_tasks").fetchone() == (
            original["id"],
            "pass",
        )
        db.execute("""INSERT INTO proof_runs(project,report)
            SELECT 'old','{"verdict":"error","durationMs":0}' FROM generate_series(1,101)""")
        rows = ws.history("old")
        assert len(rows) == 100 and rows[-1]["id"] == original["id"] + 2
        assert rows[0]["durationMs"] == 0 and rows[0]["repeat"] is None
        assert ws.projects()[0]["verdict"] == "error"
