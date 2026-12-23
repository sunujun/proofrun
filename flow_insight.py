"""Optional local action ranking. Only fixed vocabulary and counts go to MLX."""

import json
import os
import subprocess
from time import monotonic

from fastapi import HTTPException, Query

import flow_retro
import workspace as ws

MODEL = "Qwen3-0.6B · 4bit"


def _options(data):
    """Build recommendations only for problems evidenced in this period."""
    options = {}
    checks = []

    def add(code, label, action):
        options[code] = (label, action)

    active = [f for f in data["failures"] if not f["resolved"]]
    if active:
        first = active[0]
        kind = flow_retro.category(first["reason"], first["unstable"])
        checks.append(f"{first['count']} occurrences of {kind}")
        evidence = f"실행 #{first['latestRun']}에서 확인한 검사는 이 기간에 {first['count']}회 실패했습니다."
        add(
            "cause",
            f"Investigate the {kind} in the most frequent unresolved test.",
            f"{evidence} {first['hint']}",
        )
        add(
            "repeat",
            "Repeat the failed test suite to check reproducibility.",
            f"{evidence} 같은 코드로 3회 반복 실행해 실패가 매번 재현되는지 확인하세요.",
        )
        if first["count"] > 1:
            add(
                "diff",
                "Compare files changed across repeated failures.",
                f"{evidence} 이전 실패 기록과 변경 파일을 비교해 공통으로 수정된 부분을 확인하세요.",
            )
    if data["error"]:
        n = data["error"]
        checks.append(f"{n} runner errors")
        add(
            "runner",
            "Resolve runner errors by checking dependencies and the test environment.",
            f"검증 도중 실행 오류가 {n}회 발생했습니다. 오류 기록에서 테스트 실행기와 의존성 설치 상태를 먼저 확인하세요.",
        )
    if data["review"]:
        n = data["review"]
        checks.append(f"{n} reviews for skipped or missing tests")
        add(
            "coverage",
            "Check missing tests and skipped tests against the baseline.",
            f"확인이 필요한 실행이 {n}회 있었습니다. 건너뛰거나 기준 실행에서 사라진 검사를 먼저 확인하세요.",
        )
    if checks:
        if len(options) < 2:
            add(
                "history",
                "Check changed files and repeat in the same test environment.",
                "해당 실행의 변경 파일을 살펴보고 동일한 실행 환경에서 다시 검증하세요.",
            )
    else:
        if data["failures"]:
            recovered = data["failures"][0]
            add(
                "fixed",
                "Repeat the previously failing test to confirm its recovery.",
                f"실행 #{recovered['latestRun']}에서 실패했던 검사가 이후 통과했습니다. 같은 조건에서 반복 실행해 결과가 유지되는지 확인하세요.",
            )
        add(
            "sample",
            "Repeat passing tests to confirm that results are stable.",
            f"최근 {data['total']}회 중 {data['pass']}회 통과했습니다. 같은 코드로 반복 실행해 결과가 일정한지 확인하세요.",
        )
        add(
            "baseline",
            "Keep a passing run as a baseline to detect future regressions.",
            "다음 변경 전 통과한 기록을 기준으로 지정하고 새로 실패하거나 누락된 테스트를 추적하세요.",
        )
    return {
        "scenario": f"{data['days']} day test review. {data['total']} runs, {data['pass']} passed, {data['block']} blocked, {data['error']} errors, {data['review']} require review.",
        "metrics": [],
        "checks": [{"label": s, "passed": False} for s in checks]
        or [{"label": "No outstanding test failures", "passed": True}],
        "choices": [
            {"id": code, "text": option[0]} for code, option in options.items()
        ],
    }, {code: option[1] for code, option in options.items()}


def _rank(payload):
    python = ws.BASE / "advisor/.venv/bin/python"
    if (
        not python.is_file()
        or not (ws.BASE / "advisor/weights/model.safetensors").is_file()
    ):
        return None
    env = {
        k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ
    }
    env.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    try:
        process = subprocess.run(
            [str(python), "advisor_cli.py"],
            cwd=ws.BASE,
            env=env,
            input=json.dumps(payload),
            capture_output=True,
            check=True,
            timeout=30,
            encoding="utf-8",
        )
        output = json.loads(process.stdout)
        if (
            isinstance(output, dict)
            and output.get("model") == MODEL
            and isinstance(output.get("choice"), str)
        ):
            return output["choice"]
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def insight(key: str, days: int = Query(default=7, ge=1, le=90)):
    data = flow_retro.retrospective(key, days)
    if not data["total"]:
        return {"model": None, "elapsedMs": 0, "text": data["actions"][0]}
    payload, actions = _options(data)
    # Use the same lock as workspace recommendations to avoid concurrent MLX loads.
    if not ws._ranking_lock.acquire(blocking=False):
        raise HTTPException(
            409, "로컬 모델이 다른 작업을 처리 중입니다. 잠시 후 다시 시도하세요."
        )
    try:
        start = monotonic()
        choice = _rank(payload)
        elapsed = round(1000 * (monotonic() - start))
    finally:
        ws._ranking_lock.release()
    if choice not in actions:
        return {
            "model": None,
            "elapsedMs": elapsed,
            "text": "로컬 모델을 사용할 수 없어 검사 기록을 기준으로 안내합니다. "
            + data["actions"][0],
        }
    return {"text": actions[choice], "model": MODEL, "elapsedMs": elapsed}
