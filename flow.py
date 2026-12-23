"""Local agent assignments, trusted test evidence and human review."""

from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException
from psycopg.rows import dict_row
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

import flow_insight
import flow_retro
import project_api as projects
import review
import snapshots
import workspace as ws

api = APIRouter(prefix="/api/flow")
# Match the local runner's single process. Never hold a global lock over a
# filesystem scan: a large worktree must not block other projects or polling.
_lock = Lock()
_mutating = set()


def init():
    with review.connect() as db:
        db.execute(Path(__file__).with_suffix(".sql").read_text())


class Update(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )
    label: str = Field(default="", min_length=1, max_length=120)
    role: str = Field(default="개발", min_length=1, max_length=60)
    notes: str = Field(default="", max_length=4000)
    files: list[str] = Field(default_factory=list, max_length=200)
    tokens: int | None = Field(default=None, ge=0, le=10**13, strict=True)
    costUsd: float | None = Field(default=None, ge=0, le=10**8, strict=True)
    status: Literal["todo", "working"] = "todo"

    @field_validator("label", "role", "notes")
    @classmethod
    def clean(cls, value):
        if "\0" in value:
            raise ValueError("잘못된 문자가 있습니다.")
        return value

    @field_validator("files")
    @classmethod
    def relative(cls, files):
        files = [p.removeprefix("./") for p in files]
        if any(
            len(p) > 1024 or ":" in p or not snapshots._path(p.encode()) for p in files
        ):
            raise ValueError("프로젝트 기준의 소스 파일 경로를 입력하세요.")
        return list(dict.fromkeys(files))


class New(Update):
    label: str = Field(min_length=1, max_length=120)
    project: str = Field(min_length=1, max_length=100, pattern=r"^[\w-]+$")


class Guard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expectedUpdated: AwareDatetime | None = None


class Edit(Update, Guard):
    pass


def _source(key):
    root, _ = ws.resolve(key)
    source = snapshots.describe(root)
    scope = key
    if source["git"]:
        # Different worktrees of the same subproject share the same file namespace.
        common = snapshots._git(
            root, "rev-parse", "--path-format=absolute", "--git-common-dir"
        )
        scope = sha256(common + b"\0" + (snapshots._prefix(root) or b"")).hexdigest()
    return root, source, scope


def _paths(root, source):
    paths = [item["path"] for item in source["changes"]]
    # Git status keeps only the destination in a change report. A second
    # worktree editing the old name also overlaps this assignment.
    if len(paths) < 200 and any(
        item.get("status") == "renamed" for item in source["changes"]
    ):
        removed = snapshots._git(
            root,
            "diff",
            "--cached",
            "--relative",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            "--name-only",
            "--diff-filter=D",
            "-z",
            "--",
            ".",
        )
        paths.extend(
            name for raw in removed.split(b"\0") if (name := snapshots._path(raw))
        )
    return list(dict.fromkeys(paths))[:200]


@api.post("/tasks")
def create(body: New):
    root, source, scope = _source(body.project)
    with review.connect() as db:
        row = db.execute(
            """INSERT INTO proof_flow_tasks
            (project,label,role,status,notes,files,tokens,cost_usd,scope,branch,auto_files)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (
                body.project,
                body.label,
                body.role or "개발",
                body.status,
                body.notes,
                body.files or _paths(root, source),
                body.tokens,
                body.costUsd,
                scope,
                source["branch"],
                not body.files,
            ),
        ).fetchone()
        return {"id": row[0]}


def _source_changed(task, source):
    """A passing copy can be stale both at completion and at human review."""
    if not source or source.get("branch") != task["branch"]:
        return True
    try:
        root, _ = ws.resolve(task["project"])
        return (
            snapshots.fingerprint(root) != task["fingerprint"]
            or snapshots.describe(root) != source
        )
    except (ws.Invalid, snapshots.SnapshotError, OSError):
        # E.g. an Orca worktree was removed. Keep all other tasks accessible.
        return True


def _settle(db, task):
    """Reconcile with the existing runner, including completions before restart."""
    try:
        result = projects.progress(task["job"])
    except HTTPException as e:
        if e.status_code != 404:
            raise
        row = db.execute(
            """SELECT id FROM proof_runs
          WHERE project=%s AND run_trigger=%s ORDER BY id DESC LIMIT 1""",
            (task["project"], _trigger(task, task["attempts"])),
        ).fetchone()
        result = (
            {"run": row[0]}
            if row
            else {"error": "실행이 중단됐습니다. 다시 검증하세요."}
        )
    if "step" in result:
        task["step"] = result["step"]
        return True
    run_id, error = result.get("run"), result.get("error")
    verdict = None
    if run_id:
        report = db.execute(
            """SELECT run_verdict,report->>'error',run_counts->>'failed',
                    report->'source'
          FROM proof_runs WHERE project=%s AND id=%s AND run_trigger=%s""",
            (task["project"], run_id, _trigger(task, task["attempts"])),
        ).fetchone()
        if report:
            verdict, error, failed, source = report
            error = error or {
                "block": f"실패한 테스트 {failed}건을 확인하세요.",
                "review": "건너뛰거나 사라진 테스트를 확인하고 다시 검증하세요.",
            }.get(verdict)
            # A branch switch between the task scan and the runner's own
            # snapshot may preserve every file (and thus the fingerprint).
            if (source or {}).get("branch") != task["branch"]:
                error = "검증을 시작하는 동안 브랜치가 바뀌었습니다. 다시 검증하세요."
            elif verdict == "pass" and not error and _source_changed(task, source):
                error = (
                    "검증 도중 작업 폴더가 변경됐습니다. 최신 코드로 다시 검증하세요."
                )
        else:
            run_id, error = None, "검증 기록을 찾지 못했습니다. 다시 검증하세요."
    status = "review" if verdict == "pass" and not error else "failed"
    updated = db.execute(
        """UPDATE proof_flow_tasks SET status=%s,error=%s,run=%s,verdict=%s,updated=clock_timestamp()
          WHERE id=%s AND job=%s AND status='checking' RETURNING updated""",
        (status, error, run_id, verdict, task["id"], task["job"]),
    ).fetchone()
    if updated:
        # Do not hold row locks while inspecting other jobs or asking the
        # project registry for its lock. A concurrent forget cascades here.
        db.commit()
        task.update(
            status=status, run=run_id, error=error, verdict=verdict, updated=updated[0]
        )
    return bool(updated)


def _trigger(task, attempt):
    return f"agent:{task['id']}:{attempt}"


def _rows(db, number=None):
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT t.* FROM proof_flow_tasks t "
            + ("WHERE t.id=%s" if number is not None else ""),
            (number,) if number is not None else (),
        )
        rows = cur.fetchall()
    current = []
    for task in rows:
        task["step"] = None
        if task["status"] == "checking" and not _settle(db, task):
            # Another poll (typically the CLI and browser) finished first.
            # A retry or deletion can also have happened in the meantime.
            with db.cursor(row_factory=dict_row) as cur:
                task = cur.execute(
                    "SELECT * FROM proof_flow_tasks WHERE id=%s", (task["id"],)
                ).fetchone()
            if not task:
                continue
            task["step"] = None
        task["costUsd"] = task.pop("cost_usd")
        if task["run"] is None:
            task["verdict"] = None
        current.append(task)
    return current


def _task(db, number):
    rows = _rows(db, number)
    if not rows:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    if rows[0]["status"] == "checking":
        raise HTTPException(409, "검증이 끝난 후 다시 시도하세요.")
    return rows[0]


@contextmanager
def _mutation(number, guard):
    with _lock:
        if number in _mutating:
            raise HTTPException(
                409, "다른 요청이 이 작업을 변경 중입니다. 잠시 후 다시 시도하세요."
            )
        _mutating.add(number)
    try:
        with review.connect() as db:
            task = _task(db, number)
            if (
                guard
                and guard.expectedUpdated
                and guard.expectedUpdated != task["updated"]
            ):
                raise HTTPException(
                    409,
                    "다른 곳에서 작업을 변경했습니다. 최신 내용을 확인한 후 다시 시도하세요.",
                )
            yield db, task
    finally:
        with _lock:
            _mutating.discard(number)


def _public(item):
    item.pop("scope")
    item.pop("fingerprint")
    item["autoFiles"] = item.pop("auto_files")
    return item


@api.get("/tasks/{number}")
def one(number: int):
    with review.connect() as db:
        rows = _rows(db, number)
    if not rows:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    return _public(rows[0])


def _revision(db):
    # Include every ID and update timestamp so simultaneous edits and deletions
    # invalidate polling, including when the most recent task remains unchanged.
    revision, jobs = db.execute("""SELECT
      md5(coalesce(string_agg(id::text||':'||updated::text,',' ORDER BY id),'')),
      array_agg(job ORDER BY id) FILTER (WHERE status='checking')
      FROM proof_flow_tasks""").fetchone()
    if not jobs:
        return revision
    # The runner's live step can change without a database write. A job missing
    # from its active map must be reconciled, even after an interrupted restart.
    live = {v["job"]: v["step"] for v in projects.status().values()}
    if any(job not in live for job in jobs):
        return None
    return sha256(
        "|".join([revision, *(live[job] for job in jobs)]).encode()
    ).hexdigest()


@api.get("/tasks")
def tasks(since: str | None = None):
    with review.connect() as db:
        revision = _revision(db)
        if revision and since == revision:
            return {"revision": revision, "unchanged": True}
        rows = _rows(db)
    rows.sort(key=lambda item: (item["updated"], item["id"]), reverse=True)
    scopes = defaultdict(list)
    for item in rows:
        if item["status"] != "approved":
            for path in item["files"]:
                scopes[item["scope"], path].append(item["id"])
        _public(item)
    return {
        "revision": revision,
        "tasks": rows,
        "overlaps": [
            {"file": p, "tasks": ids} for (_, p), ids in scopes.items() if len(ids) > 1
        ],
    }


@api.post("/tasks/{number}")
def update(number: int, body: Edit):
    with _mutation(number, body) as (db, task):
        values = task | body.model_dump(exclude_unset=True, exclude={"expectedUpdated"})
        if "files" in body.model_fields_set:
            values["auto_files"] = not body.files
            if not body.files:
                root, source, _ = _source(task["project"])
                values["files"] = _paths(root, source)
        changed = any(
            task[k] != values[k] for k in ("role", "label", "files", "auto_files")
        )
        reset = "status" in body.model_fields_set or changed
        if (
            changed
            and "status" not in body.model_fields_set
            and task["status"] != "todo"
        ):
            values["status"] = "working"
        db.execute(
            """UPDATE proof_flow_tasks SET label=%(label)s,role=%(role)s,
            files=%(files)s,auto_files=%(auto_files)s,tokens=%(tokens)s,cost_usd=%(costUsd)s,notes=%(notes)s,
            status=%(status)s,updated=clock_timestamp(),verdict=%(verdict)s,run=%(run)s,job=%(job)s,error=%(error)s WHERE id=%(id)s""",
            values
            | (
                {"run": None, "job": None, "error": None, "verdict": None}
                if reset
                else {}
            ),
        )
    return {"id": number}


@api.post("/tasks/{number}/check")
def check(number: int, body: Guard | None = None):
    with _mutation(number, body) as (db, task):
        if task["project"] in projects.status():
            raise HTTPException(409, "이 프로젝트의 검증이 끝난 후 다시 시도하세요.")
        root, source, scope = _source(task["project"])
        paths = _paths(root, source) if task["auto_files"] else task["files"]
        signature = snapshots.fingerprint(root)
        result = projects.launch(
            task["project"], trigger=_trigger(task, task["attempts"] + 1)
        )
        db.execute(
            """UPDATE proof_flow_tasks SET status='checking',attempts=attempts+1,
          fingerprint=%s,job=%s,run=NULL,verdict=NULL,error=NULL,branch=%s,scope=%s,files=%s,updated=clock_timestamp() WHERE id=%s""",
            (
                signature,
                result["job"],
                source["branch"],
                scope,
                paths,
                number,
            ),
        )
    return {"id": number, "job": result["job"]}


@api.post("/tasks/{number}/approve")
def approve(number: int, body: Guard | None = None):
    with _mutation(number, body) as (db, task):
        if task["status"] != "review" or task["verdict"] != "pass" or not task["run"]:
            raise HTTPException(409, "최근 검증을 통과한 작업만 승인할 수 있습니다.")
        key = task["project"]
        if key in projects.status():
            raise HTTPException(409, "이 프로젝트의 검증이 끝난 후 다시 시도하세요.")
        evidence = ws.get_run(key, task["run"])
        changed = _source_changed(task, evidence["source"])
        error = None
        # Exclude another launch or baseline update during the final decision.
        with projects.locked(key):
            later = db.execute(
                """SELECT run_verdict FROM proof_runs
                WHERE project=%s AND id>%s AND run_ref='worktree'
                AND report->'source'->>'branch' IS NOT DISTINCT FROM %s
                ORDER BY id DESC LIMIT 1""",
                (key, task["run"], task["branch"]),
            ).fetchone()
            config = db.execute(
                "SELECT engine,baseline FROM proof_projects WHERE key=%s", (key,)
            ).fetchone()
            if changed or config != (evidence["engine"], evidence["baseline"]):
                error = "검증 이후 프로젝트가 변경됐습니다. 다시 검증하세요."
            elif later and later[0] != "pass":
                error = (
                    "이후 같은 작업 폴더의 검증이 통과하지 못했습니다. 다시 검증하세요."
                )
            db.execute(
                """UPDATE proof_flow_tasks SET status=%s,error=%s,updated=clock_timestamp()
                        WHERE id=%s""",
                ("failed" if error else "approved", error, number),
            )
            db.commit()
    if error:
        raise HTTPException(409, error)
    return {"id": number}


@api.post("/tasks/{number}/delete")
def delete(number: int, body: Guard | None = None):
    with _mutation(number, body) as (db, _):
        db.execute("DELETE FROM proof_flow_tasks WHERE id=%s", (number,))
    return {"id": number}


api.add_api_route("/retro/{key}", flow_retro.retrospective, methods=["GET"])
api.add_api_route("/retro/{key}/insight", flow_insight.insight, methods=["POST"])
