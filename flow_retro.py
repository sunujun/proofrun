"""Retrospectives compare equal rolling periods using saved verification evidence."""

from collections import Counter
from statistics import median

from fastapi import Query

import review
import workspace as ws


def _summary(rows):
    counts = Counter(run["verdict"] for run in rows)
    times = [run["durationMs"] for run in rows if run["verdict"] != "error"]
    return {
        "total": len(rows),
        **{v: counts[v] for v in ("pass", "block", "review", "error")},
        "passRate": round(100 * counts["pass"] / len(rows), 1) if rows else None,
        "medianMs": median(times) if times else None,
    }


_HINTS = {
    "unstable test results": "같은 사본의 반복 검사에서 결과가 달랐습니다. 시간과 실행 순서, 공유 상태를 확인하세요.",
    "assertion failure": "검사에서 기대한 값과 실제 값을 비교하고 입력값과 경계 조건을 확인하세요.",
    "test timeout": "완료되지 않은 비동기 작업과 외부 요청을 확인하세요.",
    "module import error": "실행 환경의 패키지 설치 여부와 모듈 경로를 확인하세요.",
    "type error": "호출부의 인자 타입과 비어 있는 값의 처리 방식을 확인하세요.",
    "reference error": "참조한 변수의 선언 위치와 초기화 순서를 확인하세요.",
    "snapshot mismatch": "변경된 출력과 저장된 스냅샷을 비교해 의도한 변경인지 확인하세요.",
    "functional test failure": "마지막 실패 기록에서 변경 파일을 확인하고 같은 조건으로 다시 검증하세요.",
}


def category(reason, unstable):
    if unstable:
        return "unstable test results"
    text = reason.casefold()
    # The Node runner stores redacted Korean diagnoses. Python retains the
    # exception class. Neither source needs raw logs for the local model.
    if "단언 실패" in text or "assert" in text or "expect" in text:
        return "assertion failure"
    if "제한 시간을 초과" in text or "timeout" in text:
        return "test timeout"
    if "import" in text or "modulenotfound" in text:
        return "module import error"
    if "typeerror" in text:
        return "type error"
    if "referenceerror" in text or "nameerror" in text:
        return "reference error"
    if "스냅샷 비교" in text or "snapshot" in text:
        return "snapshot mismatch"
    return "functional test failure"


def _failures(db, key, days):
    # Extract each report once. Accessing a compressed JSONB report in the
    # per-test SELECT otherwise decompresses the same report for every test.
    # Keep the ref and branch separate so switching branches cannot close a failure.
    rows = db.execute(
        """
      WITH runs AS MATERIALIZED (
        SELECT id,run_ref AS ref,report->'source'->>'branch' AS branch,
               report->'tests' AS items
        FROM proof_runs WHERE project=%s AND started >= now()-%s*interval '1 day'
      ), tests AS (
        SELECT r.id AS run,r.ref,r.branch,t.id,t.status,t.unstable
        FROM runs r CROSS JOIN LATERAL jsonb_to_recordset(r.items)
        AS t(id text,status text,unstable boolean)
      ), stats AS (
        SELECT ref,branch,id,count(*) FILTER (WHERE status='failed') AS failures,
          max(run) FILTER (WHERE status='failed') AS last_failure,
          max(run) FILTER (WHERE status='passed') AS last_pass,
          coalesce(bool_or(unstable),false) AS unstable
        FROM tests GROUP BY ref,branch,id HAVING bool_or(status='failed')
      ), ranked AS (
        SELECT *,coalesce(last_pass>last_failure,false) AS fixed FROM stats
        ORDER BY fixed,failures DESC,last_failure DESC,id LIMIT 50
      )
      SELECT t,s.failures,s.last_failure,s.fixed,s.unstable,s.ref,s.branch
      FROM ranked s JOIN runs r ON s.last_failure=r.id
      CROSS JOIN LATERAL jsonb_array_elements(r.items) t
      WHERE t->>'id'=s.id
      ORDER BY s.fixed,s.failures DESC,s.last_failure DESC,s.id
      """,
        (key, days),
    ).fetchall()
    result = []
    for test, count, last, fixed, unstable, ref, branch in rows:
        reason = test.get("message") or "실패 메시지가 없습니다."
        result.append(
            {
                "file": test["file"],
                "name": test["name"],
                "count": count,
                "latestRun": last,
                "reason": reason,
                "hint": _HINTS[category(reason, unstable)],
                "resolved": fixed,
                "unstable": unstable,
                "ref": ref,
                "branch": branch,
            }
        )
    return result


def _actions(summary, failures):
    if not summary["total"]:
        return ["프로젝트에서 첫 검증을 실행하면 이 기간의 결과를 비교할 수 있습니다."]
    actions = []
    active = next((f for f in failures if not f["resolved"]), None)
    if active:
        actions.append(
            f"실행 #{active['latestRun']} · {active['count']}회 실패. {active['hint']}"
        )
    if summary["error"]:
        actions.append(
            "실행 오류가 발생한 기록에서 의존성 설치와 테스트 실행 환경을 확인하세요."
        )
    if summary["review"]:
        actions.append(
            "건너뛴 테스트와 기준 실행에서 사라진 테스트가 의도한 변경인지 확인하세요."
        )
    return actions or [
        "다음 변경 전에 통과한 실행을 기준으로 지정해 검사 누락과 회귀를 추적하세요."
    ]


def _markdown(days, summary, previous, failures, actions):
    lines = [
        f"## 최근 {days}일 검증 회고",
        "",
        "| 구간 | 전체 | 통과 | 실패 | 확인 필요 | 실행 오류 | 통과율 | 실행 시간 중앙값 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, s in (("최근", summary), ("직전", previous)):
        rate = f"{s['passRate']}%" if s["total"] else "—"
        duration = f"{s['medianMs']} ms" if s["medianMs"] is not None else "—"
        lines.append(
            f"| {label} {days}일 | {s['total']} | {s['pass']} | {s['block']} | {s['review']} | {s['error']} | {rate} | {duration} |"
        )
    lines.extend(["", "통과율에는 실행 오류를 포함하고, 시간 집계에서는 제외했습니다."])
    if failures:
        lines.extend(
            [
                "",
                "### 실패 기록",
                "",
                "검사 이름과 경로를 제외하고 최대 50건을 표시합니다.",
                "",
            ]
        )
        for f in failures:
            state = "후속 통과" if f["resolved"] else "후속 통과 미확인"
            if f["unstable"]:
                state += " · 반복 결과 불일치"
            lines.append(
                f"- 실행 #{f['latestRun']} · {f['ref']} · {f['count']}회 실패 · {state}"
            )
    lines.extend(["", "### 다음 작업", "", *(f"- {item}" for item in actions)])
    return "\n".join(lines)


def retrospective(key: str, days: int = Query(default=7, ge=1, le=90)):
    ws.resolve(key)
    with review.connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        rows = db.execute(
            """
          SELECT started>=now()-%s*interval '1 day',id,started,
            run_verdict, (run_duration #>> '{}')::float,
            (run_counts->>'failed')::int,
            CASE WHEN row_number() OVER (ORDER BY id DESC)<=100
              THEN (report->>'unstable')::int END
          FROM proof_runs WHERE project=%s AND started>=now()-%s*interval '1 day'
          ORDER BY id ASC""",
            (days, key, days * 2),
        ).fetchall()
        recent, prior = [], []
        for current, num, at, verdict, duration, failed, unstable in rows:
            (recent if current else prior).append(
                {
                    "id": num,
                    "created": at.isoformat(),
                    "verdict": verdict,
                    "durationMs": duration,
                    "failed": failed,
                    "unstable": unstable or 0,
                }
            )
        failures = _failures(db, key, days) if any(r["failed"] for r in recent) else []
    summary, previous = _summary(recent), _summary(prior)
    actions = _actions(summary, failures)
    return dict(
        project=key,
        days=days,
        **summary,
        previous=previous,
        trend=recent[-100:],
        failures=failures,
        actions=actions,
        markdown=_markdown(days, summary, previous, failures, actions),
    )
