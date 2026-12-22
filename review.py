"""Only measured evidence and signed-off rules can decide a verdict."""

import hashlib
import json
import math
import os
import subprocess
import time
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parent
RAW = (ROOT / "data/board.json").read_bytes()
DATASET = hashlib.sha256(RAW).hexdigest()
SOURCE = json.loads(RAW)
CASES = {
    "large": "1,000개 카드 보드",
    "mobile-4Mbps": "모바일 · 4Mbps",
    "mobile": "모바일 · 제한 없음",
    "desktop": "데스크톱 · 기본 보드",
}
METRICS = {
    "fcpMs": ("첫 콘텐츠 표시", "ms"),
    "liveMs": ("실시간 연결 표시", "ms"),
    "filterMs": ("필터 후 두 프레임", "ms"),
    "cards": ("초기 렌더링 카드", "개"),
    "dom": ("DOM 요소", "개"),
    "scriptBytes": ("JavaScript 전송량", "B"),
}
OPTIONS = {
    "correctness": "실패한 기능 테스트부터 재현하세요.",
    "bundle": "긴 목록에 쓰는 모듈이 초기 번들에 포함되는지 확인하세요.",
    "latency": "느린 네트워크에서 첫 화면과 실시간 연결을 따로 측정하세요.",
    "confirm": "같은 조건에서 표본을 더 모아 결과를 확인하세요.",
}
SUITES = {"board": 6, "edits": 68, "sync": 26, "notes": 27, "views": 10}


def connect():
    return psycopg.connect(
        os.getenv("DATABASE_URL") or (ROOT / ".pg/dsn").read_text().strip(),
        connect_timeout=4,
    )


def validate_source(source):
    for stage in ["before", "after"]:
        if len(source[stage]) != len(CASES) or {
            x["name"] for x in source[stage]
        } != set(CASES):
            raise ValueError("시나리오 불일치")
        for case in source[stage]:
            if len(case["samples"]) != case["runs"] or case["runs"] != 5:
                raise ValueError("표본 수 불일치")
            for metric in METRICS:
                vals = [r[metric] for r in case["samples"]]
                if any(
                    type(v) not in (int, float) or not math.isfinite(v) or v < 0
                    for v in vals
                ):
                    raise ValueError("잘못된 측정값")
                if math.floor(sorted(vals)[2] + 0.5) != case["median"][metric]:
                    raise ValueError("기록된 중앙값 불일치")
    for c in CASES:
        a, b = [
            next(x for x in source[stage] if x["name"] == c)
            for stage in ["before", "after"]
        ]
        if any(a[k] != b[k] for k in ("width", "height", "count")):
            raise ValueError("측정 조건 불일치")


def initialize():
    validate_source(SOURCE)
    with connect() as db:
        db.execute((ROOT / "schema.sql").read_text())
        with db.cursor() as cur:
            cur.executemany(
                """INSERT INTO fold_samples VALUES(%s,%s,%s,%s,%s,%s)
                ON CONFLICT (dataset,scenario,stage,metric,n) DO UPDATE SET value=EXCLUDED.value""",
                [
                    (DATASET, case["name"], stage, n, key, row[key])
                    for stage in ["before", "after"]
                    for case in SOURCE[stage]
                    for n, row in enumerate(case["samples"], 1)
                    for key in METRICS
                ],
            )


def compare(key, before, after):
    if before <= 0 or after < 0:
        raise ValueError("비교할 수 없는 표본")
    change = (after - before) / before * 100
    label, unit = METRICS[key]
    return {
        "id": key,
        "label": label,
        "before": before,
        "after": after,
        "unit": unit,
        "change": round(change, 1),
        "status": "warn" if change > 5 else "pass",
    }


def get_evidence(scenario):
    with connect() as db:
        rows = db.execute(
            """SELECT metric, stage,
          floor(percentile_disc(0.5) within group (order by value) + 0.5)::bigint,
          array_agg(value ORDER BY n)
          FROM fold_samples WHERE dataset=%s AND scenario=%s GROUP BY metric,stage""",
            (DATASET, scenario),
        ).fetchall()
    med = {(key, stage): m for key, stage, m, values in rows if len(values) == 5}
    if len(med) != 2 * len(METRICS):
        raise ValueError("표본 누락")
    samples = {key: {} for key in METRICS}
    for key, stage, _, values in rows:
        src = next(x for x in SOURCE[stage] if x["name"] == scenario)
        if values != [row[key] for row in src["samples"]]:
            raise ValueError("DB와 원자료 불일치")
        samples[key][stage] = values
    return [
        compare(key, med[key, "before"], med[key, "after"]) for key in METRICS
    ], samples


def check_output(checks):
    if len(checks) != len(SUITES) or {c["id"] for c in checks} != set(SUITES):
        raise ValueError("검증 그룹 누락")
    for c in checks:
        if (
            c["count"] != SUITES[c["id"]]
            or type(c["failedCount"]) != int
            or not 0 <= c["failedCount"] <= c["count"]
            or c["passed"] is not (c["failedCount"] == 0)
        ):
            raise ValueError("테스트 개수와 결과가 일치하지 않음")


def decide(checks, metrics):
    check_output(checks)
    if any(not c["passed"] for c in checks):
        return "block", "correctness"
    if any(m["status"] == "warn" and m["id"] == "scriptBytes" for m in metrics):
        return "review", "bundle"
    if any(m["status"] == "warn" for m in metrics):
        return "review", "latency"
    return "pass", "confirm"


def advise(payload, expected):
    start = time.monotonic()
    try:
        proc = subprocess.run(
            [str(ROOT / "advisor/.venv/bin/python"), "advisor_cli.py"],
            cwd=ROOT,
            capture_output=True,
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            check=True,
            timeout=30,
        )
        output = json.loads(proc.stdout)
        choice = output["choice"]
        if choice not in OPTIONS or not isinstance(output["model"], str):
            raise ValueError()
        model = output["model"]
    except (subprocess.SubprocessError, OSError, KeyError, TypeError, ValueError):
        model, choice = None, None
    return {
        "model": model,
        "choice": choice,
        "accepted": choice == expected,
        "action": OPTIONS[expected],
        "suggested": OPTIONS.get(choice),
        "elapsedMs": round(1000 * (time.monotonic() - start)),
    }


def run(scenario, mode):
    started = time.monotonic()
    if scenario not in CASES or mode not in ("standard", "negative"):
        raise ValueError("unknown input")
    args = ["node", "tools/fold-checks.mjs"]
    if mode == "negative":
        args.append("--negative-control")
    checks = json.loads(
        subprocess.run(
            args, cwd=ROOT, capture_output=True, check=True, timeout=40, text=True
        ).stdout
    )
    check_output(checks)
    metrics, samples = get_evidence(scenario)
    verdict, expected = decide(checks, metrics)
    if mode == "negative" and verdict != "block":
        raise ValueError("음성 대조군의 실패를 감지하지 못했습니다.")
    payload = {
        "scenario": CASES[scenario],
        "metrics": metrics,
        "checks": checks,
        "choices": [{"id": k, "text": v} for k, v in OPTIONS.items()],
    }
    advice = advise(payload, expected)
    case = next(x for x in SOURCE["after"] if x["name"] == scenario)
    report = {
        "scenario": scenario,
        "label": CASES[scenario],
        "mode": mode,
        "checks": checks,
        "metrics": metrics,
        "samples": samples,
        "verdict": verdict,
        "advice": advice,
        "sourceDate": SOURCE["date"],
        "viewport": [case["width"], case["height"]],
        "cards": case["count"],
        "runs": case["runs"],
        "elapsedMs": round((time.monotonic() - started) * 1000),
    }
    with connect() as db:
        if mode == "standard":
            control = db.execute(
                """SELECT id,report->'checks' FROM fold_reports
              WHERE dataset=%s AND mode='negative' AND scenario=%s AND verdict='block'
              ORDER BY id DESC LIMIT 1""",
                (DATASET, scenario),
            ).fetchone()
            if control:
                board = next((v for v in control[1] if v["id"] == "board"), {})
                if (
                    board.get("rendered", 0) >= 40
                    and board.get("limit") == 40
                    and not board["passed"]
                ):
                    report["control"] = {
                        "id": control[0],
                        "rendered": board["rendered"],
                        "limit": board["limit"],
                    }
        seq, created = db.execute(
            """INSERT INTO fold_reports (scenario,mode,dataset,verdict,report)
             VALUES(%s,%s,%s,%s,%s) RETURNING id,created""",
            (scenario, mode, DATASET, verdict, Jsonb(report)),
        ).fetchone()
    return {**report, "id": seq, "created": created.isoformat()}


def report(seq=None):
    with connect() as db:
        result = db.execute(
            "SELECT id,created,report FROM fold_reports WHERE dataset=%s"
            + (" AND id=%s" if seq is not None else "")
            + " ORDER BY id DESC LIMIT 1",
            (DATASET, seq) if seq is not None else (DATASET,),
        ).fetchone()
    if result is None:
        return None
    return {**result[2], "id": result[0], "created": result[1].isoformat()}


def history():
    with connect() as db:
        rows = db.execute(
            """SELECT id,created,scenario,mode,verdict,report->'advice'->>'model'
            FROM fold_reports WHERE dataset=%s ORDER BY id DESC LIMIT 50""",
            (DATASET,),
        ).fetchall()
    return [
        {
            "id": i,
            "created": dt.isoformat(),
            "scenario": s,
            "label": CASES[s],
            "mode": m,
            "verdict": v,
            "model": a,
        }
        for i, dt, s, m, v, a in rows
    ]
