"""Validate trusted, parallel worktrees without staging, committing or switching."""

import hashlib
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from time import monotonic
from typing import Literal

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

import orca_bridge
import orca_merge
import project_api as projects
import review
import snapshots
import workspace as ws

api = APIRouter(prefix="/api/orca")


def init():
    with review.connect() as db:
        db.execute("""
        CREATE TABLE IF NOT EXISTS proof_orca_links (
           project text PRIMARY KEY REFERENCES proof_projects(key) ON DELETE CASCADE,
           repo text NOT NULL, agent text NOT NULL, linked timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE IF NOT EXISTS proof_orca_checks (
           id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, repo text NOT NULL,
           report jsonb NOT NULL
        );
        CREATE INDEX IF NOT EXISTS proof_orca_recent ON proof_orca_checks (repo,id DESC);
        """)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Connect(Body):
    folder: str = Field(min_length=1, max_length=4096)
    agent: str = Field(default="", max_length=60, pattern=r"^[^\x00-\x1f]*$")
    name: str = Field(default="", max_length=60)
    engine: Literal["auto", "node", "jest", "vitest", "unittest", "pytest"] = "auto"


class Disconnect(Body):
    tree: str = Field(min_length=1, max_length=100)


class Check(Body):
    repo: str = Field(pattern=r"^[a-f0-9]{24}$")
    trees: list[str] = Field(min_length=2, max_length=6)


def scope(path):
    return _group(orca_merge._identity(path))


def _group(identity):
    common, prefix = identity.common, identity.prefix
    group = hashlib.sha256(os.fsencode(common) + b"\x00" + prefix).hexdigest()[:24]
    label = common.parent.name if common.name == ".git" else common.stem
    if prefix:
        label += " / " + os.fsdecode(prefix.rstrip(b"/"))
    return group, label


@api.post("/connect")
def connect(body: Connect):
    path = ws.directory(body.folder)
    try:
        group, _ = scope(path)
    except orca_merge.MergeError as e:
        raise ws.Invalid(str(e)) from None
    # Do not change the engine, watcher or baseline of an existing registration.
    with projects._registry, projects._state, review.connect() as db:
        entry = db.execute(
            "SELECT key FROM proof_projects WHERE folder=%s", (str(path),)
        ).fetchone()
        if entry:
            key = entry[0]
            if key in projects.current:
                raise HTTPException(409, "검증이 끝난 후 다시 연결하세요.")
            _, known = ws.resolve(key)
            if body.engine not in ("auto", known["engine"]):
                raise ws.Invalid(
                    "기존 프로젝트의 실행기와 다릅니다. 프로젝트 설정을 확인하세요."
                )
        else:
            key = ws.enroll(str(path), body.name or None, body.engine)
        _, known = ws.resolve(key)
        db.execute(
            """INSERT INTO proof_orca_links(project,repo,agent) VALUES (%s,%s,%s)
              ON CONFLICT(project) DO UPDATE SET repo=excluded.repo,
                 agent=coalesce(nullif(excluded.agent,''), proof_orca_links.agent)""",
            (key, group, body.agent.strip()),
        )
    return {"id": key, "name": known["label"], "repo": group}


@api.post("/disconnect")
def disconnect(body: Disconnect):
    with projects.locked(body.tree), review.connect() as db:
        db.execute("DELETE FROM proof_orca_links WHERE project=%s", (body.tree,))
    return {"id": body.tree}


def _tree(key, repo, agent, live, *, freeze=False):
    root, info = ws.resolve(key)
    identity = orca_merge._identity(root)
    actual, label = _group(identity)
    if repo != actual:
        raise ws.Invalid("연결한 Git 저장소가 달라졌습니다. 다시 연결하세요.")
    revision = orca_merge._revision(root, identity) if freeze else None
    meta = orca_merge.describe(root, identity=identity)
    live_item = live.get(str(root), {})
    return (
        label,
        root,
        {
            "id": key,
            "name": info["label"],
            "agent": agent or live_item.get("agent", ""),
            "path": str(root),
            "branch": meta["branch"] or "",
            "head": meta["head"],
            "fingerprint": meta["fingerprint"],
            "engine": info["engine"],
            "files": [item["path"] for item in meta["changes"]],
            **({"revision": revision} if freeze else {}),
        },
    )


@api.get("")
def listing():
    available, raw = orca_bridge.discover()
    live = {item["path"]: item for item in raw}
    groups = {}
    messages = []
    if not available:
        messages.append("Orca가 응답하지 않아 연결해 둔 작업 폴더를 표시합니다.")
    with review.connect() as db:
        rows = db.execute(
            "SELECT project,repo,agent FROM proof_orca_links ORDER BY linked"
        ).fetchall()
        history = db.execute("""SELECT report FROM (
            SELECT id, report,row_number() OVER(PARTITION BY repo ORDER BY id DESC) AS n
            FROM proof_orca_checks WHERE repo IN (SELECT repo FROM proof_orca_links)
            ) q WHERE n <= 12 ORDER BY id DESC LIMIT 120""").fetchall()
    for key, repo, agent in rows:
        try:
            name, _, tree = _tree(key, repo, agent, live)
        except (ws.Invalid, orca_merge.MergeError, snapshots.SnapshotError, OSError):
            messages.append(
                f"연결 {key}의 폴더를 확인하세요. 해제하려면 proofrun orca disconnect {key}"
            )
            continue
        groups.setdefault(repo, {"id": repo, "name": name, "trees": []})[
            "trees"
        ].append(tree)
    return {
        "available": available,
        "note": " ".join(messages),
        "groups": list(groups.values()),
        "history": [row[0] for row in history],
    }


@contextmanager
def _reserve(keys):
    # Ordinary runs, Flow approvals and watchers share the same per-project lock.
    with projects._state:
        if any(key in projects.current for key in keys):
            raise HTTPException(409, "같은 작업에서 검증이 진행 중입니다.")
        for key in keys:
            projects.current[key] = {
                "job": secrets.token_hex(10),
                "key": key,
                "step": "Orca 통합 검증",
                "started": monotonic(),
                "ref": "worktree",
                "trigger": "orca",
            }
    try:
        yield
    finally:
        with projects._state:
            for key in keys:
                projects.current.pop(key, None)


def _empty(tree, status, note, files=None):
    return {
        "id": tree["id"],
        "name": tree["name"],
        "agent": tree.get("agent", ""),
        "head": tree.get("head", ""),
        "fingerprint": tree.get("fingerprint", ""),
        "branch": tree.get("branch", ""),
        "status": status,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "ms": 0,
        "failures": [],
        "files": files if files is not None else tree["files"],
        "note": note,
    }


def _execute(tree, copy, source, expected=()):
    try:
        result = ws.execute(copy, tree["engine"], source, timeout=120)
        tests = result["tests"]
        counts = ws.totals(tests)
        # Keep only sanitized labels in memory; a missing hash is not actionable.
        labels = {
            case["id"]: " · ".join(
                str(case[k]) for k in ("file", "name") if case.get(k)
            )[:500]
            or case["id"]
            for case in tests
        }
        missing = sorted(set(expected) - labels.keys())
        bad = [case for case in tests if case["status"] != "passed"]
        # A large skipped suite should never hide the failing test below the cap.
        bad.sort(key=lambda case: case["status"] != "failed")
        item = _empty(
            tree,
            "fail" if counts["failed"] else "skipped" if missing or bad else "pass",
            "",
        )
        item.update(
            passed=counts["passed"],
            failed=counts["failed"],
            skipped=counts["skipped"],
            ms=result["durationMs"],
        )
        item["failures"] = [
            (
                labels[t["id"]]
                + " · "
                + str(
                    t.get("message")
                    or ("실패" if t["status"] == "failed" else "건너뜀")
                )
            )[:720]
            for t in bad[:30]
        ]
        notes = []
        if missing:
            notes.append(
                f"개별 실행에서 발견한 테스트 {len(missing)}개가 통합 실행에서 사라졌습니다."
            )
            details = expected if isinstance(expected, dict) else {}
            item["failures"].extend(
                "누락 · " + details.get(i, i)[:500] for i in missing[:12]
            )
        if len(bad) > 30:
            notes.append(f"실패·건너뜀 {len(bad)}개 중 30개만 표시합니다.")
        if len(missing) > 12:
            notes.append("누락된 테스트는 12개만 표시합니다.")
        item["note"] = " ".join(notes)
        return item, labels
    except OSError:
        return _empty(tree, "error", "임시 폴더와 실행기 접근 권한을 확인하세요."), {}
    except (RuntimeError, ValueError) as e:
        return _empty(tree, "error", str(e)[:380]), {}


def _single(pair):
    source, tree = pair
    try:
        with snapshots.prepare(source) as (copy, digest):
            if digest != tree["revision"].digest:
                raise HTTPException(
                    409,
                    str(orca_merge.DriftError(source, phase="검증용 사본 생성")),
                )
            return _execute(tree, copy, source)
    except OSError:
        return _empty(tree, "error", "작업 폴더 또는 임시 폴더를 확인하세요."), {}
    except (RuntimeError, ws.Invalid) as e:
        return _empty(tree, "error", str(e)[:320]), {}


def _run(name, repo, entries):
    paths = [p for p, _ in entries]
    before = [tree["revision"] for _, tree in entries]
    engine = entries[0][1]["engine"]
    base = snapshots._git(
        paths[0],
        "merge-base",
        "--octopus",
        *[m.identity.head for m in before],
        optional=True,
    )
    base = base.decode().strip() if base else ""
    touched = set()
    overlaps = set()
    for root, tree in entries:
        if base and base != tree["head"]:
            changes = orca_merge.describe(root, base)["changes"]
            tree["files"] = [item["path"] for item in changes]
        overlaps.update(touched.intersection(tree["files"]))
        touched.update(tree["files"])
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_single, entries))
    items = [r[0] for r in results]
    combined = {
        "id": "combined",
        "name": "통합 결과",
        "engine": engine,
        "files": sorted(touched),
    }
    try:
        with orca_merge.combined(paths, expected=before) as preview:
            overlaps = set(preview["overlaps"])
            base = preview["base"]
            combined["files"] = preview["files"]
            if engine in ("vitest", "jest", "node"):
                snapshots._packages(paths[0], preview["root"])
            expected = {}
            for _, labels in results:
                expected.update(labels)
            final, _ = _execute(combined, preview["root"], paths[0], expected)
    except orca_merge.DriftError as e:
        raise HTTPException(409, str(e)) from None
    except OSError:
        final = _empty(combined, "error", "임시 폴더와 테스트 의존성을 확인하세요.")
    except orca_merge.MergeError as e:
        final = _empty(
            combined,
            "conflict" if e.conflicts else "error",
            str(e),
            e.conflicts or None,
        )
    else:
        # The context manager has already verified both sides of the test run.
        before = None
    if before is not None:
        orca_merge._revisions(paths, before)
    overall = next(
        (
            status
            for status in ("error", "conflict", "fail", "skipped")
            if any(item["status"] == status for item in [*items, final])
        ),
        "pass",
    )
    return {
        "status": overall,
        "id": secrets.token_hex(8),
        "repo": repo,
        "name": name,
        "created": datetime.now(UTC).isoformat(),
        "base": base,
        "engine": engine,
        "overlaps": sorted(overlaps),
        "individual": items,
        "combined": final,
    }


@api.post("/check")
def check(body: Check):
    if len(set(body.trees)) != len(body.trees) or any(
        not t.isalnum() or len(t) > 100 for t in body.trees
    ):
        raise ws.Invalid("서로 다른 연결을 선택하세요.")
    with _reserve(body.trees):
        with review.connect() as db:
            agents = dict(
                db.execute(
                    "SELECT project,agent FROM proof_orca_links WHERE repo=%s AND project=ANY(%s)",
                    (body.repo, body.trees),
                ).fetchall()
            )
        if len(agents) != len(body.trees):
            raise ws.Invalid("같은 저장소에 연결된 작업만 검증할 수 있습니다.")
        try:
            trees = [
                _tree(k, body.repo, agents[k], {}, freeze=True) for k in body.trees
            ]
            if len({t[2]["engine"] for t in trees}) > 1:
                raise ws.Invalid("동일한 테스트 실행기를 선택하세요.")
            report = _run(
                trees[0][0], body.repo, [(root, tree) for _, root, tree in trees]
            )
        except orca_merge.DriftError as e:
            raise HTTPException(409, str(e)) from None
        except orca_merge.MergeError as e:
            raise ws.Invalid(str(e)) from None
        with review.connect() as db:
            db.execute(
                "INSERT INTO proof_orca_checks(repo,report) VALUES (%s,%s)",
                (body.repo, Jsonb(report)),
            )
            db.execute(
                "DELETE FROM proof_orca_checks WHERE id IN (SELECT id FROM proof_orca_checks WHERE repo=%s ORDER BY id DESC OFFSET 30)",
                (body.repo,),
            )
        return report
