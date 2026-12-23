"""Local, bounded comparisons of Proofrun's next-check recommendations."""

from __future__ import annotations

import json
import logging
import os
import select
import subprocess
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Thread
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from fastapi import Path as Param
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

import review
from lab_engine import LABELS, evaluate, inference_input, predict, seeds

api = APIRouter(prefix="/api/lab")
ROOT = Path(__file__).resolve().parent
WORKER = ROOT / "advisor/.venv/bin/python"
WEIGHTS = ROOT / "advisor/weights/model.safetensors"
# The lock is tied to a dedicated DB session, not the lifetime of an HTTP request.
LOCK = 7205661389323
MAX_CUSTOM = 100


def models():
    has_model = WORKER.is_file() and WEIGHTS.is_file()
    return [
        {
            "id": "qwen",
            "name": "Qwen3 · 기본",
            "available": has_model,
            "description": "실패한 기능을 우선하고, 모두 통과하면 성능 경고만 전달합니다.",
        },
        {
            "id": "qwen2",
            "name": "Qwen3 · 우선순위",
            "available": has_model,
            "description": "같은 가중치에 모든 수치와 점검 순서, 경고 기준을 함께 제시합니다.",
        },
        {
            "id": "centroid",
            "name": "최근접 중심",
            "available": True,
            "description": "별도 예제 24건으로 학습한 분류기입니다. 기능 실패 여부와 두 변화율을 비교합니다.",
        },
        {
            "id": "rules",
            "name": "규칙",
            "available": True,
            "description": "기능 실패, JS 증가, 표시 지연 순서로 확인합니다. 증가율이 5%를 넘으면 경고합니다.",
        },
    ]


def _claim(db):
    return db.execute("SELECT pg_try_advisory_lock(%s)", (LOCK,)).fetchone()[0]


def _recover(db):
    db.execute(
        """UPDATE proof_lab_runs SET status='error',error='이전 평가가 중단됐습니다. 다시 실행하세요.' WHERE status='running'"""
    )


def init():
    with review.connect() as db:
        db.execute((ROOT / "lab.sql").read_text())
        with db.cursor() as cur:
            cur.executemany(
                """INSERT INTO proof_lab_cases (id,title,failed,js,latency,expected,custom) VALUES (%s,%s,%s,%s,%s,%s,false)
                  ON CONFLICT(id) DO NOTHING""",
                list(seeds()),
            )
        if _claim(db):
            _recover(db)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Relabel(Input):
    expected: Literal["correctness", "bundle", "latency", "confirm"]


class ChangeLabel(Relabel):
    previous: Literal["correctness", "bundle", "latency", "confirm"] | None = None


class Example(Relabel):
    title: str = Field(min_length=1, max_length=80)
    failed: bool
    js: float = Field(ge=-100, le=10000)
    latency: float = Field(ge=-100, le=10000)

    @field_validator("title")
    @classmethod
    def nonempty(cls, title):
        if not title.strip() or not title.isprintable():
            raise ValueError("예제 이름을 입력하세요.")
        return title.strip()


class Selection(Input):
    models: list[Literal["rules", "centroid", "qwen", "qwen2"]] = Field(
        min_length=1, max_length=4
    )


class Batch(Selection):
    scope: Literal["quick", "all", "custom"]


class ProjectRun(Input):
    run: int = Field(ge=1, le=2**63 - 1)
    expected: Literal["correctness", "confirm"]


class OrcaRun(Input):
    orca: str = Field(pattern=r"^[a-f0-9]{16}$")
    expected: Literal["correctness", "confirm"]


class Evidence(Selection):
    sources: list[ProjectRun | OrcaRun] = Field(min_length=1, max_length=100)
    scope: Literal["evidence"] = "evidence"


Number = Annotated[int, Param(ge=1, le=2**63 - 1)]


def get_cases(db, scope="all"):
    qualifier = {"quick": "id<=12 OR custom", "custom": "custom", "all": "true"}[scope]
    with db.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT id,title,failed,js,latency,expected,custom FROM proof_lab_cases WHERE "
            + qualifier
            + " ORDER BY id"
        ).fetchall()


def _run(row):
    row["created"] = row["created"].isoformat()
    row["total"] = row["size"] * len(row["models"])
    return row


def get_runs(db, number=None):
    columns = "id,created,status,scope,jsonb_array_length(snapshot) AS size,models,progress,error,cancel AS canceling"
    with db.cursor(row_factory=dict_row) as cur:
        if number is None:
            rows = cur.execute(
                "SELECT " + columns + " FROM proof_lab_runs ORDER BY id DESC LIMIT 50"
            ).fetchall()
            return [_run(row) for row in rows]
        row = cur.execute(
            "SELECT "
            + columns
            + ", snapshot AS cases,results FROM proof_lab_runs WHERE id=%s",
            (number,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "평가 기록이 없습니다.")
        return _run(row)


def get_logs(db):
    # Existing reports are the source of truth; never duplicate a project name,
    # path, or advice in a second table after the user removes a project.
    # Read in stable time order before extracting advice so reaching the
    # limit stops decompression of older, potentially very large reports.
    rows = db.execute(
        """
        WITH ordered AS MATERIALIZED (
          SELECT 'project' AS source,r.id,r.project,p.label,r.started AS created,
                 r.run_verdict AS verdict,r.report
          FROM proof_runs r JOIN proof_projects p ON r.project=p.key
          UNION ALL
          SELECT 'fold',id,'fold',NULL,created,verdict,report
          FROM fold_reports WHERE dataset=%s
          ORDER BY created DESC,id DESC,source
        ), logs AS MATERIALIZED (
          SELECT source,id,project,coalesce(label,report->>'label') AS label,
                 created,verdict,report->'advice' AS advice
          FROM ordered
        )
        SELECT * FROM logs WHERE jsonb_typeof(advice)='object' LIMIT 100""",
        (review.DATASET,),
    ).fetchall()
    return [
        {
            "source": source,
            "id": i,
            "project": project,
            "label": label or "Fold",
            "created": created.isoformat(),
            "verdict": verdict,
            "model": adv.get("model"),
            "choice": adv.get("choice"),
            "action": adv.get("action", ""),
            "cached": bool(adv.get("cached")),
            "accepted": bool(adv.get("accepted")),
            "elapsedMs": None if adv.get("cached") else adv.get("elapsedMs"),
        }
        for source, i, project, label, created, verdict, adv in rows
        if isinstance(adv, dict)
    ]


@api.get("")
def summary(section: Literal["all", "eval", "logs"] = "all"):
    with review.connect() as db:
        result = {"labels": LABELS}
        if section != "logs":
            result.update(models=models(), cases=get_cases(db), runs=get_runs(db))
        if section != "eval":
            result["logs"] = get_logs(db)
        return result


@api.get("/runs/{number}")
def detail(number: Number):
    with review.connect() as db:
        return get_runs(db, number)


@api.get("/runs/{number}/progress")
def progress(number: Number):
    # Do not read or transfer input snapshots or per-case outputs on every tick.
    with review.connect() as db, db.cursor(row_factory=dict_row) as cur:
        query = (
            "SELECT status,progress,cancel AS canceling FROM proof_lab_runs WHERE id=%s"
        )
        row = cur.execute(query, (number,)).fetchone()
        if row is None:
            raise HTTPException(404, "평가 기록이 없습니다.")
        if row["status"] == "running" and _claim(db):
            # The worker's dedicated connection was lost. Only recover when we
            # own the same advisory lock. Recheck in case it just finished.
            _recover(db)
            row = cur.execute(query, (number,)).fetchone()
        return row


@api.post("/cases")
def add(case: Example):
    with review.connect() as db:
        db.execute("LOCK TABLE proof_lab_cases IN SHARE ROW EXCLUSIVE MODE")
        count = db.execute(
            "SELECT COUNT(*) FROM proof_lab_cases WHERE custom"
        ).fetchone()[0]
        if count >= MAX_CUSTOM:
            raise HTTPException(
                409, "개인 예제는 최대 100개입니다. 기존 예제를 정리해 주세요."
            )
        seq = db.execute(
            """INSERT INTO proof_lab_cases(title,failed,js,latency,expected)
          VALUES (%s,%s,%s,%s,%s) RETURNING id""",
            (case.title, case.failed, case.js, case.latency, case.expected),
        ).fetchone()[0]
        return {"id": seq}


@api.post("/cases/{number}")
def relabel(number: Number, body: ChangeLabel):
    with review.connect() as db:
        row = db.execute(
            "SELECT expected FROM proof_lab_cases WHERE id=%s FOR UPDATE", (number,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "예제를 찾지 못했습니다.")
        if body.previous is not None and body.previous != row[0]:
            raise HTTPException(
                409, "다른 창에서 기대 결과가 바뀌었습니다. 예제를 다시 열어 주세요."
            )
        db.execute(
            "UPDATE proof_lab_cases SET expected=%s WHERE id=%s",
            (body.expected, number),
        )
    return {"id": number}


@api.post("/cases/{number}/remove")
def remove(number: Number):
    with review.connect() as db:
        if not db.execute(
            "DELETE FROM proof_lab_cases WHERE id=%s AND custom", (number,)
        ).rowcount:
            raise HTTPException(404, "삭제할 개인 예제가 없습니다.")
    return {"id": number}


class Canceled(Exception):
    pass


@contextmanager
def _worker():
    # Keep one MLX load for all cases. No source code, identity, project path
    # or reference label is sent to the advisor. Only local weights are used.
    proc = subprocess.Popen(
        [str(WORKER), "lab_worker.py"],
        cwd=ROOT,
        env={
            k: os.environ[k]
            for k in ["PATH", "HOME", "TMPDIR", "LANG"]
            if k in os.environ
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )
    try:
        yield proc
    finally:
        proc.stdin.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()


def _infer(proc, model, row, canceled):
    request = {
        "model": model,
        "input": inference_input(row),
        "choices": [{"id": k, "text": v} for k, v in review.OPTIONS.items()],
    }
    raw = json.dumps(request).encode() + b"\n"
    if proc.stdin.write(raw) != len(raw):
        raise RuntimeError("interrupted")
    deadline = monotonic() + 45
    buffer = bytearray()
    while monotonic() < deadline:
        readable, _, _ = select.select([proc.stdout], [], [], 0.5)
        if readable:
            # A readable pipe might contain only part of a line. Never block
            # waiting for the newline outside the timeout and cancel checks.
            chunk = os.read(proc.stdout.fileno(), 2048 - len(buffer))
            if not chunk:
                raise ValueError("incomplete model response")
            buffer.extend(chunk)
            if len(buffer) >= 2048:
                raise ValueError("model response too long")
        if buffer.endswith(b"\n"):
            reply = json.loads(buffer)
            if (
                reply["choice"] not in LABELS
                or not 0 <= reply["ms"] < 45000
                or not 0 < reply["tokens"] <= 8192
            ):
                raise ValueError("invalid response")
            return reply
        if canceled():
            raise Canceled
    raise TimeoutError


def _run_batch(db, seq, cases, selected):
    deadline = monotonic() + 480

    def canceled():
        return db.execute(
            "SELECT cancel FROM proof_lab_runs WHERE id=%s", (seq,)
        ).fetchone()[0]

    with db:
        try:
            results = []
            completed = 0
            proc = None
            with ExitStack() as resources:
                for model in selected:
                    predictions = []
                    if model in ("qwen", "qwen2") and proc is None:
                        proc = resources.enter_context(_worker())
                    for row in cases:
                        if monotonic() > deadline:
                            raise TimeoutError
                        if (proc is not None or completed % 10 == 0) and canceled():
                            raise Canceled
                        if model in ("qwen", "qwen2"):
                            output = _infer(proc, model, row, canceled)
                        else:
                            output = predict(model, row)
                        predictions.append(dict(id=row["id"], **output))
                        completed += 1
                        if model.startswith("qwen") or completed % 10 == 0:
                            db.execute(
                                "UPDATE proof_lab_runs SET progress=%s WHERE id=%s",
                                (completed, seq),
                            )
                    if canceled():
                        raise Canceled
                    results.append(evaluate(model, cases, predictions))
                    db.execute(
                        "UPDATE proof_lab_runs SET progress=%s,results=%s WHERE id=%s",
                        (completed, Jsonb(results), seq),
                    )
            if not db.execute(
                "UPDATE proof_lab_runs SET status='done' WHERE id=%s AND NOT cancel",
                (seq,),
            ).rowcount:
                raise Canceled
            return
        except Canceled:
            error = "사용자가 중지한 평가입니다."
        except TimeoutError:
            error = "평가 시간이 초과됐습니다. 예제나 모델 수를 줄여 다시 실행하세요."
        except Exception as exc:  # noqa: BLE001 - background task records only the exception type
            # Background boundary. Keep the case body and local paths private.
            logging.getLogger(__name__).error(
                "Evaluation %s failed (%s)", seq, type(exc).__name__
            )
            error = "평가를 마치지 못했습니다. 로컬 모델과 데이터베이스를 확인하고 다시 실행하세요."
        db.execute(
            "UPDATE proof_lab_runs SET status='error',error=%s WHERE id=%s",
            (error, seq),
        )


def evidence_cases(db, sources):
    """Read immutable report IDs. Only expose the actual test signal to models."""
    seen, rows = set(), []
    for source in sources:
        if isinstance(source, ProjectRun):
            key = source.run
            item = db.execute(
                "SELECT project,run_verdict,run_counts FROM proof_runs WHERE id=%s",
                (key,),
            ).fetchone()
            if not item:
                raise HTTPException(404, f"프로젝트 실행 #{key}을 찾지 못했습니다.")
            project, verdict, counts = item
            counts = counts or {}
            failed = counts.get("failed", 0) > 0
            ready = (verdict == "block" and failed) or (
                verdict == "pass"
                and not failed
                and counts.get("passed", 0) > 0
                and not counts.get("skipped")
            )
            info = {"run": key, "project": project, "title": f"프로젝트 실행 #{key}"}
        else:
            key = source.orca
            item = db.execute(
                "SELECT report FROM proof_orca_checks WHERE report->>'id'=%s", (key,)
            ).fetchone()
            if not item:
                raise HTTPException(404, f"Orca 통합 기록 {key}을 찾지 못했습니다.")
            report = item[0]
            combined = report["combined"]
            failed = combined["status"] == "fail" and combined["failed"] > 0
            ready = failed or (combined["status"] == "pass" and combined["passed"] > 0)
            info = {
                "orca": key,
                "tree": report["individual"][0]["id"],
                "title": f"Orca 통합 검사 · {key}",
            }
        if key in seen:
            raise HTTPException(422, "같은 실행은 한 번만 지정하세요.")
        if not ready:
            raise HTTPException(
                422,
                f"{info['title']} · 실제 테스트 실패 또는 전체 통과 기록만 평가할 수 있습니다.",
            )
        seen.add(key)
        rows.append(
            dict(
                **info,
                id=len(rows) + 1,
                failed=failed,
                expected=source.expected,
                js=None,
                latency=None,
                custom=False,
            )
        )
    return rows


@api.post("/evidence")
def compare_evidence(batch: Evidence):
    return _start(batch)


@api.post("/run")
def start(batch: Batch):
    return _start(batch)


def _start(batch):
    if len(set(batch.models)) != len(batch.models):
        raise HTTPException(422, "중복 없이 비교할 모델을 선택하세요.")
    if set(batch.models) - {m["id"] for m in models() if m["available"]}:
        raise HTTPException(409, "로컬 모델을 설치한 뒤 실행하세요.")
    db = review.connect()
    try:
        db.autocommit = True
        if not _claim(db):
            raise HTTPException(409, "다른 평가를 진행 중입니다.")
        _recover(db)
        cases = (
            evidence_cases(db, batch.sources)
            if isinstance(batch, Evidence)
            else get_cases(db, batch.scope)
        )
        if not cases:
            raise HTTPException(422, "평가할 개인 예제를 먼저 추가하세요.")
        seq = db.execute(
            """INSERT INTO proof_lab_runs(scope,models,snapshot,status)
            VALUES (%s,%s,%s,'running') RETURNING id""",
            (batch.scope, Jsonb(batch.models), Jsonb(cases)),
        ).fetchone()[0]
        Thread(
            target=_run_batch, args=(db, seq, cases, batch.models), daemon=True
        ).start()
    except Exception:
        db.close()
        raise
    return {"id": seq}


@api.post("/runs/{number}/cancel")
def cancel(number: Number):
    with review.connect() as db:
        if not db.execute(
            "UPDATE proof_lab_runs SET cancel=true WHERE id=%s AND status='running'",
            (number,),
        ).rowcount:
            raise HTTPException(409, "이미 종료된 평가입니다.")
    return {"id": number}
