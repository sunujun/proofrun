from contextlib import asynccontextmanager
from threading import Lock
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

import flow
import lab
import orca_api
import project_api
import review
import workspace


@asynccontextmanager
async def lifespan(app):
    review.initialize()
    project_api.init()
    lab.init()
    flow.init()
    orca_api.init()
    try:
        yield
    finally:
        project_api.watchers.stop()


app = FastAPI(title="Proofrun", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
busy = Lock()
app.include_router(project_api.api)
app.include_router(lab.api)
app.include_router(flow.api)
app.include_router(orca_api.api)


@app.exception_handler(workspace.Invalid)
@app.exception_handler(RuntimeError)
async def invalid(request: Request, error):
    if (
        isinstance(error, workspace.Invalid)
        or error.__class__.__module__ == "snapshots"
    ):
        return JSONResponse({"detail": str(error)[:220]}, status_code=400)
    return JSONResponse(
        {"detail": "로컬 처리에 실패했습니다. 프로젝트 상태를 확인하세요."},
        status_code=500,
    )


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["large", "mobile-4Mbps", "desktop", "mobile"] = "large"
    mode: Literal["standard", "negative"] = "standard"


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method == "POST" and (
        request.headers.get("origin") not in (None, str(request.base_url).rstrip("/"))
        or request.headers.get("x-proofrun") != "local"
    ):
        return JSONResponse({"detail": "local request only"}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


@app.get("/api/history")
def logs():
    return review.history()


@app.get("/api/fold/setup")
def fold_setup():
    # Inspect only the fixed demo path. Never clone or execute a sibling project on view.
    repo = review.ROOT.parent / "fold-workspace"
    if not (repo / ".git").exists():
        return {"missing": "repository"}
    if not (repo / "node_modules/vitest/vitest.mjs").is_file():
        return {"missing": "dependencies"}
    return {"missing": None}


@app.get("/api/report")
def result(id: int | None = None):
    data = review.report(id)
    if data is None:
        raise HTTPException(404, "아직 기록이 없습니다.")
    return data


@app.post("/api/run")
def execute(body: Change):
    if not busy.acquire(blocking=False):
        raise HTTPException(409, "다른 검증이 진행 중입니다.")
    try:
        return review.run(body.scenario, body.mode)
    except Exception as error:
        raise HTTPException(
            503,
            "검증이 중단됐습니다. Fold 의존성과 데이터베이스를 확인하세요. 새 판정은 저장하지 않았습니다.",
        ) from error
    finally:
        busy.release()


app.mount("/", StaticFiles(directory=review.ROOT / "web", html=True), name="ui")
