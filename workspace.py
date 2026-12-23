"""Proofrun projects: only registered, trusted roots and a small list of runners."""

import re
import secrets
import subprocess
import time
from pathlib import Path
from threading import Lock

from psycopg.types.json import Jsonb

import proofnode
import proofpython
import review
import snapshots
import stability

BASE = Path(__file__).resolve().parent
ENGINES = ("vitest", "jest", "node", "pytest", "unittest")


class Invalid(ValueError):
    pass


def initialize():
    with review.connect() as db:
        db.execute((BASE / "projects.sql").read_text())


def directory(path):
    if not path or "\x00" in path or len(path) > 4096:
        raise Invalid("로컬 폴더 경로를 확인하세요.")
    try:
        path = Path(path).expanduser()
        if not path.is_absolute():
            raise Invalid(
                "Finder에서 복사한 전체 경로 또는 ~/로 시작하는 경로를 사용하세요."
            )
        root = path.resolve(strict=True)
    except (OSError, RuntimeError) as e:
        raise Invalid("등록할 폴더를 찾을 수 없습니다.") from e
    if (
        not root.is_dir()
        or root == Path.home()
        or len(root.parts) < 3
        or root == BASE
        or root in Path.home().parents
    ):
        raise Invalid("프로젝트의 최상위 폴더를 선택하세요.")
    if any(
        name
        in {".ssh", ".git", "node_modules", ".pg", ".venv", ".aws", ".codex", ".gnupg"}
        for name in root.parts
    ):
        raise Invalid("소스 프로젝트 폴더를 선택하세요.")
    return root


def inspect(folder):
    root = directory(folder)
    engines = list(
        dict.fromkeys(proofnode.available(root) + proofpython.available(root))
    )
    return {"label": root.name, "engines": engines, "git": (root / ".git").exists()}


def enroll(folder, label=None, engine="auto"):
    root = directory(folder)
    info = inspect(str(root))
    if label is None or not label.strip():
        label = root.name
    label = label.strip()
    if len(label) > 60 or re.search(r"[\x00-\x1f<>/\\]", label):
        raise Invalid("프로젝트 이름은 60자 이내로 입력하세요.")
    if engine == "auto":
        if not info["engines"]:
            raise Invalid(
                "테스트 도구를 찾지 못했습니다. 프로젝트 의존성을 설치하고 실행기를 직접 선택하세요."
            )
        engine = info["engines"][0]
    if engine not in ENGINES:
        raise Invalid("지원하는 실행기를 선택하세요.")
    stat = root.stat()
    with review.connect() as db:
        saved = db.execute(
            """INSERT INTO proof_projects(key,label,folder,engine,device,inode) VALUES(%s,%s,%s,%s,%s,%s)
          ON CONFLICT (folder) DO UPDATE SET label=excluded.label,engine=excluded.engine,
          baseline=CASE WHEN proof_projects.engine=excluded.engine AND proof_projects.inode=excluded.inode THEN proof_projects.baseline END,
          device=excluded.device,inode=excluded.inode
          WHERE proof_projects.device=excluded.device AND proof_projects.inode=excluded.inode
          RETURNING key""",
            (secrets.token_hex(6), label, str(root), engine, stat.st_dev, stat.st_ino),
        ).fetchone()
    if not saved:
        raise Invalid(
            "같은 경로의 폴더가 교체됐습니다. 기존 프로젝트의 기록을 백업한 뒤 등록을 해제하고 다시 추가하세요."
        )
    return saved[0]


def resolve(key):
    with review.connect() as db:
        row = db.execute(
            "SELECT folder,label,engine,device,inode,baseline FROM proof_projects WHERE key=%s",
            (key,),
        ).fetchone()
    if not row:
        raise Invalid("등록된 프로젝트를 찾지 못했습니다.")
    root = directory(row[0])
    st = root.stat()
    if str(root) != row[0] or (st.st_dev, st.st_ino) != row[3:5]:
        raise Invalid(
            "프로젝트 폴더가 교체됐습니다. 기존 기록을 백업한 뒤 설정에서 등록을 해제하고 다시 추가하세요."
        )
    return root, {"key": key, "label": row[1], "engine": row[2], "baseline": row[5]}


def forget(key):
    with review.connect() as db:
        if not db.execute(
            "DELETE FROM proof_projects WHERE key=%s RETURNING key", (key,)
        ).fetchone():
            raise Invalid("프로젝트를 찾지 못했습니다.")


def projects():
    with review.connect() as db:
        rows = db.execute("""SELECT key,label,engine,baseline,folder,latest.id,latest.verdict,latest.started
            FROM proof_projects p LEFT JOIN LATERAL (SELECT id,run_verdict AS verdict,started FROM proof_runs r
            WHERE r.project=p.key ORDER BY id DESC LIMIT 1) latest ON TRUE ORDER BY created ASC""").fetchall()
    return [
        {
            "key": k,
            "label": l,
            "engine": e,
            "baseline": b,
            "path": display_path(path),
            "latest": i,
            "verdict": v,
            "created": t.isoformat() if t else None,
        }
        for k, l, e, b, path, i, v, t in rows
    ]


def display_path(folder):
    try:
        return "~/" + str(Path(folder).relative_to(Path.home()))
    except ValueError:
        return folder


def details(key):
    root, project = resolve(key)
    return {**project, "path": display_path(root), "source": snapshots.describe(root)}


def get_run(key, number):
    with review.connect() as db:
        row = db.execute(
            "SELECT id,started,report FROM proof_runs WHERE project=%s AND id=%s",
            (key, number),
        ).fetchone()
    if not row:
        raise Invalid("이 프로젝트에 해당 실행 기록이 없습니다.")
    return {**row[2], "id": row[0], "created": row[1].isoformat()}


def set_baseline(key, number=None):
    if number is not None:
        _, project = resolve(key)
        selected = get_run(key, number)
        if (
            selected["engine"] != project["engine"]
            or selected["verdict"] == "error"
            or not selected.get("tests")
        ):
            raise Invalid("동일 실행기로 완료한 검증을 기준으로 선택하세요.")
    with review.connect() as db:
        db.execute("UPDATE proof_projects SET baseline=%s WHERE key=%s", (number, key))
    return {"baseline": number}


def history(key):
    with review.connect() as db:
        rows = db.execute(
            """SELECT id,started,run_verdict,run_ref,run_counts,run_engine,
            run_duration,run_trigger,run_repeat FROM proof_runs
            WHERE project=%s ORDER BY id DESC LIMIT 100""",
            (key,),
        ).fetchall()
    return [
        {
            "id": i,
            "created": t.isoformat(),
            "verdict": v,
            "ref": r,
            "counts": c,
            "engine": e,
            "durationMs": d,
            "trigger": g,
            "repeat": n,
        }
        for i, t, v, r, c, e, d, g, n in rows
    ]


def save(key, report):
    with review.connect() as db:
        row = db.execute(
            "INSERT INTO proof_runs(project,report) VALUES(%s,%s) RETURNING id,started",
            (key, Jsonb(report)),
        ).fetchone()
    return {**report, "id": row[0], "created": row[1].isoformat()}


def totals(tests):
    counts = {k: 0 for k in ("passed", "failed", "skipped")}
    ids = set()
    if not tests:
        raise Invalid("발견된 검사가 없습니다.")
    for t in tests:
        if t["id"] in ids or t["status"] not in counts:
            raise Invalid("중복되거나 처리할 수 없는 테스트 결과입니다.")
        ids.add(t["id"])
        counts[t["status"]] += 1
    return dict(total=len(tests), **counts)


def changes(previous, current):
    old = {t["id"]: t["status"] for t in previous}
    new = {t["id"]: t["status"] for t in current}
    common = old.keys() & new.keys()
    delta = {
        "added": len(new.keys() - old.keys()),
        "removed": len(old.keys() - new.keys()),
        "regressed": sum(old[i] == "passed" and new[i] != "passed" for i in common),
        "fixed": sum(old[i] == "failed" and new[i] == "passed" for i in common),
    }
    # Also account for skipped → passed/failed and failed → skipped.
    other = sum(old[i] != new[i] for i in common) - delta["regressed"] - delta["fixed"]
    if other:
        delta["other"] = other
    return delta


def execute(root, engine, source, timeout=120):
    if engine in ("vitest", "jest", "node"):
        return proofnode.run(root, engine, timeout)
    if engine in ("pytest", "unittest"):
        return proofpython.run(root, engine, timeout, source=source)
    raise Invalid("실행기 설정을 확인하세요.")


# The model sees just two possible inputs. Cache only valid choices for
# this server session. Test results, deltas and decisions are never cached.
_ranking_lock = Lock()
_rankings = {}


def _rank(failed):
    with _ranking_lock:
        if failed in _rankings:
            return {**_rankings[failed], "cached": True}
        result = _infer(failed)
        if result.get("model") and result.get("choice") in review.OPTIONS:
            _rankings[failed] = dict(result)
        return {**result, "cached": False}


def _infer(failed):
    payload = {
        "scenario": "Local test check",
        "metrics": [],
        "checks": [{"label": "Automated tests", "passed": not bool(failed)}],
        "choices": [{"id": k, "text": v} for k, v in review.OPTIONS.items()],
    }
    expected = "correctness" if failed else "confirm"
    return review.advise(payload, expected)


def recommend(counts, delta, repeat=1):
    failed = counts["failed"]
    result = _rank(bool(failed))
    if failed:
        action = f"실패한 {failed}건을 같은 조건에서 먼저 재현하고, 수정 뒤 전체 검사를 다시 실행하세요."
    elif delta and delta["removed"]:
        action = f"기준에 있던 {delta['removed']}건이 사라졌습니다. 파일 이름이나 검사 범위가 바뀌었는지 확인하세요."
    elif counts["skipped"]:
        action = f"건너뛴 {counts['skipped']}건을 살펴보세요. 필요한 환경 설정이나 실행 조건이 빠졌을 수 있습니다."
    elif repeat > 1:
        action = f"같은 코드로 {repeat}회 모두 통과했습니다. 변경한 기능에 빠진 테스트가 없는지 확인하세요."
        result["accepted"] = False
    else:
        action = "반복 실행으로 같은 코드에서 결과가 바뀌는 항목이 있는지 확인할 수 있습니다."
    if not failed and (counts["skipped"] or delta and delta["removed"]):
        result["accepted"] = False
    return {
        "model": result["model"],
        "cached": result["cached"],
        "elapsedMs": None if result["cached"] else result.get("elapsedMs"),
        "accepted": result["accepted"],
        "choice": result["choice"],
        "action": action,
    }


def run_once(key, ref="worktree", trigger="manual", progress=lambda _: None, repeat=1):
    if ref not in ("HEAD", "worktree"):
        raise Invalid("실행할 버전을 선택하세요.")
    original, project = resolve(key)
    start = time.monotonic()
    source = snapshots.describe(original)
    if ref == "HEAD" and not source["head"]:
        raise Invalid("첫 커밋이 있는 Git 프로젝트만 HEAD를 검사할 수 있습니다.")
    previous = get_run(key, project["baseline"]) if project["baseline"] else None
    if ref == "HEAD":
        source = dict(source, changes=[])
    base = {
        "engine": project["engine"],
        "ref": ref,
        "trigger": trigger,
        "source": source,
        "repeat": repeat,
        "baseline": project["baseline"],
    }
    try:
        progress("검증용 사본 준비")
        with snapshots.prepare(original, ref) as (sandbox, fingerprint):
            current_source = snapshots.describe(original)
            if ref == "HEAD":
                current_source["changes"] = []
            if (
                fingerprint and fingerprint != snapshots.fingerprint(original)
            ) or source != current_source:
                raise Invalid(
                    "사본을 만드는 도중 코드가 바뀌었습니다. 다시 실행하세요."
                )
            outcomes = stability.repeat_run(
                sandbox, original, project["engine"], repeat, execute, progress
            )
            for outcome in outcomes:
                totals(outcome["tests"])
            result = stability.summarize(outcomes)
        tests = result["tests"]
        counts = totals(tests)
        delta = changes(previous["tests"], tests) if previous else None
        verdict = (
            "block"
            if counts["failed"]
            else "review"
            if counts["skipped"] or (delta and delta["removed"])
            else "pass"
        )
        progress("다음 점검 항목 검토")
        advice = recommend(counts, delta, repeat)
        if result["unstable"]:
            advice.update(
                action=f"실행별로 결과가 달라진 검사 {result['unstable']}건의 순서, 시간, 외부 의존성을 확인하세요.",
                accepted=False,
            )
        report = dict(
            **base,
            tests=tests,
            counts=counts,
            verdict=verdict,
            delta=delta,
            durationMs=result["durationMs"],
            advice=advice,
            unstable=result["unstable"],
            times=result["times"],
        )
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
        error = (
            str(e)
            if isinstance(e, RuntimeError | Invalid)
            else "검증에 필요한 도구나 파일을 확인하세요."
        )
        report = dict(
            **base,
            verdict="error",
            error=error[:320]
            .replace(str(original), "[프로젝트]")
            .replace(str(Path.home()), "~"),
            tests=[],
            counts={"total": 0, "passed": 0, "failed": 0, "skipped": 0},
            durationMs=0,
        )
    report["elapsedMs"] = round((time.monotonic() - start) * 1000)
    return save(key, report)


def benchmarks(key):
    resolve(key)
    with review.connect() as db:
        rows = db.execute(
            """SELECT id,created,label,unit,outcome FROM proof_benchmarks
            WHERE project=%s ORDER BY id DESC LIMIT 20""",
            (key,),
        ).fetchall()
    return [
        {"id": i, "created": t.isoformat(), "label": l, "unit": u, "outcome": o}
        for i, t, l, u, o in rows
    ]


def save_benchmark(key, label, unit, outcome):
    with review.connect() as db:
        saved = db.execute(
            """INSERT INTO proof_benchmarks(project,label,unit,outcome)
            VALUES(%s,%s,%s,%s) RETURNING id""",
            (key, label, unit, Jsonb(outcome)),
        ).fetchone()
    return saved[0]
