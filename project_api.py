"""Local workspace services shared by Proofrun's CLI and browser."""

import secrets
from contextlib import contextmanager
from threading import Lock, Thread
from time import monotonic
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

import handoff
import locale_audit
import perf_lab
import watch
import workspace as ws

api = APIRouter(prefix="/api/projects")
_state = Lock()
_registry = Lock()
current = {}
done = {}


def init():
    ws.initialize()


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Location(Body):
    folder: str = Field(min_length=1, max_length=4096)


class Registration(Location):
    label: str | None = None
    engine: Literal["auto", "vitest", "jest", "node", "pytest", "unittest"] = "auto"
    trusted: Literal[True]


class Baseline(Body):
    number: int | None = Field(default=None, ge=1)


class Toggle(Body):
    enabled: bool


class Run(Body):
    repeat: int = Field(default=1, ge=1, le=5, strict=True)
    ref: Literal["worktree", "HEAD"] = "worktree"


@contextmanager
def locked(key):
    with _state:
        if key in current:
            raise HTTPException(409, "검증이 끝난 후 다시 시도하세요.")
        yield


def launch(key, ref="worktree", trigger="manual", repeat=1):
    ws.resolve(key)
    job = secrets.token_hex(10)
    with locked(key):
        current[key] = {
            "job": job,
            "key": key,
            "step": "대기 중",
            "started": monotonic(),
            "ref": ref,
            "trigger": trigger,
        }

    def status(step):
        with _state:
            current[key]["step"] = step

    def background():
        try:
            result = ws.run_once(key, ref, trigger, status, repeat)
            out = {"job": job, "key": key, "run": result["id"]}
        except Exception as e:  # noqa: BLE001 - release the job even on unexpected errors
            out = {
                "job": job,
                "key": key,
                "error": str(e)[:200]
                if isinstance(e, ws.Invalid | RuntimeError)
                else "실행이 중단됐습니다. 저장소와 데이터베이스 연결을 확인하세요.",
            }
        with _state:
            current.pop(key, None)
            done[job] = out
            if len(done) > 256:
                done.pop(next(iter(done)))

    Thread(target=background, daemon=True).start()
    return {"job": job, "key": key}


def from_watch(key):
    try:
        launch(key, trigger="watch")
        return True
    except HTTPException as e:
        if e.status_code == 409:
            return False
        raise


watchers = watch.Watchers(ws.resolve, from_watch)


def status():
    with _state:
        return {
            k: {**v, "elapsed": int(monotonic() - v["started"])}
            for k, v in current.items()
        }


@api.get("")
def listing():
    return {
        **watchers.state(),
        "projects": ws.projects(),
        "busy": status(),
        "engines": ws.ENGINES,
    }


@api.post("/inspect")
def preview(body: Location):
    return ws.inspect(body.folder)


@api.post("")
def register(body: Registration):
    with _registry:
        with _state:
            if current:
                raise HTTPException(409, "실행 중인 검증을 마친 뒤 등록하세요.")
            key = ws.enroll(body.folder, body.label, body.engine)
        watchers.disable(key)
        return {"key": key}


@api.get("/jobs/{job}")
def progress(job: str):
    for task in status().values():
        if job == task["job"]:
            return task
    with _state:
        if job in done:
            return done[job]
    raise HTTPException(
        404, "실행 정보를 찾지 못했습니다. 프로젝트의 기록을 확인하세요."
    )


@api.get("/{key}")
def detail(key: str):
    return {**ws.details(key), "history": ws.history(key)}


@api.post("/{key}/run")
def start(key: str, body: Run):
    return launch(key, body.ref, repeat=body.repeat)


@api.post("/{key}/forget")
def forget(key: str):
    with _registry:
        with locked(key):
            ws.forget(key)
        watchers.disable(key)
    return {"removed": True}


@api.post("/{key}/baseline")
def base(key: str, body: Baseline):
    with locked(key):
        return ws.set_baseline(key, body.number)


@api.get("/{key}/runs/{number}")
def result(key: str, number: int):
    return ws.get_run(key, number)


@api.post("/{key}/watch")
def monitor(key: str, body: Toggle):
    with _registry:
        if body.enabled:
            watchers.enable(key)
        else:
            watchers.disable(key)
    return watchers.state()


class Comparison(Body):
    raw: str = Field(min_length=1, max_length=1_048_576)
    label: str = Field(min_length=1, max_length=72)
    unit: str = Field(min_length=1, max_length=12)
    budget: float = Field(default=5.0, ge=0, le=10_000)
    higher: bool = False
    save: bool = False


class Locales(Body):
    base: str = Field(min_length=1, max_length=1024)
    target: str = Field(min_length=1, max_length=1024)


class Draft(Body):
    number: int = Field(ge=1)
    kind: Literal["agent", "pr"] = "pr"
    names: bool = False


@api.get("/{key}/perf")
def comparisons(key: str):
    return {
        "history": ws.benchmarks(key),
        "example": (ws.BASE / "examples/performance/fcp.csv").read_text(),
    }


@api.post("/{key}/perf")
def compare(key: str, body: Comparison):
    ws.resolve(key)
    if (
        not body.label.strip()
        or not body.unit.strip()
        or any(ord(c) < 32 for c in body.label + body.unit)
    ):
        raise ws.Invalid("지표 이름과 단위를 확인하세요.")
    try:
        outcome = perf_lab.analyze(body.raw, body.budget, body.higher)
    except (ValueError, ArithmeticError, RecursionError) as e:
        raise ws.Invalid(
            str(e)
            if isinstance(e, ValueError)
            else "측정값의 범위와 입력 형식을 확인하세요."
        ) from e
    for side in ("before", "after"):
        outcome[side].pop("values", None)
    result = {
        "label": body.label.strip(),
        "unit": body.unit.strip(),
        "outcome": outcome,
    }
    if body.save:
        result["id"] = ws.save_benchmark(key, **result)
    return result


@api.get("/{key}/locale")
def dictionaries(key: str):
    root, _ = ws.resolve(key)
    try:
        return {"files": locale_audit.discover(root)}
    except RuntimeError as e:
        raise ws.Invalid(str(e)) from e


@api.post("/{key}/locale")
def translation_check(key: str, body: Locales):
    root, _ = ws.resolve(key)
    try:
        return locale_audit.audit(root, body.base, body.target)
    except RuntimeError as e:
        raise ws.Invalid(str(e)) from e


@api.post("/{key}/draft")
def compose(key: str, body: Draft):
    report = ws.get_run(key, body.number)
    try:
        return {"text": handoff.render(report, body.kind, body.names)}
    except ValueError as e:
        raise ws.Invalid(str(e)) from e
