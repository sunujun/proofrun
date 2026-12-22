"""Fresh process and a separate writable source copy for every attempt."""

import shutil
import statistics
import tempfile
from pathlib import Path


def repeat_run(prepared, source, engine, attempts, execute, progress):
    if not 1 <= attempts <= 5:
        raise ValueError("실행 횟수는 1~5회입니다.")
    outcomes = []
    for i in range(attempts):
        progress(f"테스트 실행 {i + 1}/{attempts}")
        if attempts == 1:
            outcomes.append(execute(prepared, engine, source))
        else:
            with tempfile.TemporaryDirectory(prefix="proofrun-loop-") as work:
                root = Path(work) / "project"
                shutil.copytree(prepared, root, symlinks=True)
                outcomes.append(execute(root, engine, source))
    return outcomes


def summarize(runs):
    grouped = {}
    for r in runs:
        seen = set()
        for row in r["tests"]:
            name = row["id"]
            if name in seen:
                raise RuntimeError("실행 중 중복된 테스트를 발견했습니다.")
            seen.add(name)
            grouped.setdefault(name, {})
    data = {key: [] for key in grouped}
    for r in runs:
        tests = {item["id"]: item for item in r["tests"]}
        for key, series in data.items():
            series.append(tests.get(key))
    rows = []
    for samples in data.values():
        trace = [x["status"] if x else "missing" for x in samples]
        state = (
            "failed"
            if "failed" in trace
            else "skipped"
            if any(status != "passed" for status in trace)
            else "passed"
        )
        worst = next((x for x in samples if x and x["status"] == state), None)
        result = dict(worst or next(x for x in samples if x), status=state)
        result["durationMs"] = round(
            statistics.median(x["durationMs"] for x in samples if x), 2
        )
        if len(runs) > 1:
            result.update(trace=trace, unstable=len(set(trace)) > 1)
        rows.append(result)
    return {
        "tests": rows,
        "unstable": sum(bool(r.get("unstable")) for r in rows),
        "times": [r["durationMs"] for r in runs],
        "durationMs": round(statistics.median(r["durationMs"] for r in runs)),
    }
