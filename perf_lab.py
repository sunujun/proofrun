"""Compare nonnegative observations. Source labels, paths and raw uploads are not returned.

CSV: before,after or version + durationMs/sumActualDurationMs/actualDuration/value.
JSON: {"before":[...],"after":[...]}, two ordered arrays or equivalent row objects.
Ordered columns and equal-length arrays are paired by row. For long form, provide
pair or eventId (optionally with run). Raw Profiler updates for the same event
are summed only when distinct commitTime values identify the commits. Mounts
are excluded. Pre-filter warmups before import. This is a descriptive comparison,
not a significance test.
"""

import argparse
import csv
import io
import json
import math
import re
import statistics
import sys
from pathlib import Path

MAX_BYTES = 1_048_576
MAX_ROWS = 10_000
MIN_SAMPLES = 5
_NAMES = {
    "before": ("before", "baseline", "pre", "A", "변경 전", "개선 전"),
    "after": ("after", "candidate", "post", "B", "변경 후", "개선 후"),
}
_MEASURES = ("sumActualDurationMs", "durationMs", "value", "actualDuration")


def _number(value):
    if isinstance(value, str):
        value = value.strip()
        if len(value) > 64 or not re.fullmatch(
            r"[+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value
        ):
            raise ValueError("측정값에는 단위 없이 숫자만 입력하세요.")
    elif type(value) not in (float, int):
        raise ValueError("측정값이 숫자가 아닙니다.")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError("측정값의 크기를 확인하세요.") from None
    if not math.isfinite(number) or not 0 <= number <= 2**53 - 1:
        raise ValueError("측정값은 0 이상의 유한한 숫자여야 합니다.")
    return number


def _fields(pairs):
    result = {}
    for name, value in pairs:
        name = name.strip()
        if not name or name in result:
            raise ValueError("열 이름이 비어 있거나 중복됩니다.")
        result[name] = value
    return result


def _key(value):
    if type(value) is float and not math.isfinite(value):
        raise ValueError("실행 및 표본 번호로 유한한 숫자 또는 문자를 사용하세요.")
    if type(value) not in (str, int, float) or not str(value).strip():
        raise ValueError("비어 있는 실행 또는 표본 번호가 있습니다.")
    return str(value).strip()


def _rows(data):
    if not data or not isinstance(data[0], dict):
        raise ValueError("열 이름이 있는 측정 자료를 입력하세요.")
    fields = data[0].keys()
    if any(not isinstance(row, dict) or row.keys() != fields for row in data):
        raise ValueError("모든 행에 같은 열이 있어야 합니다.")
    if {"before", "after"} <= fields:
        if "version" in fields:
            raise ValueError("전후 열과 버전 열 중 한 형식만 사용하세요.")
        return [r["before"] for r in data], [r["after"] for r in data], True, 0
    measures = [name for name in _MEASURES if name in fields]
    if "version" not in fields or len(measures) != 1:
        raise ValueError("before,after 열 또는 version과 측정값 열 한 개가 필요합니다.")
    measure = measures[0]
    profiler = measure == "actualDuration"
    pair_key = next((k for k in ("pair", "eventId", "inputId") if k in fields), None)
    samples = {"before": {}, "after": {}}
    ignored = 0
    seen = set()
    ids = {}
    for index, row in enumerate(data):
        label = _key(row["version"]).casefold()
        stage = next(
            (
                k
                for k, labels in _NAMES.items()
                if any(label == x.casefold() for x in labels)
            ),
            None,
        )
        if not stage:
            raise ValueError("version에 before 또는 after를 입력하세요.")
        if profiler:
            phase = row.get("phase", "update")
            if phase == "mount":
                ignored += 1
                continue
            if phase not in ("update", "nested-update"):
                raise ValueError("Profiler 단계가 올바르지 않습니다.")
        key = (_key(row.get("run", 0)), _key(row[pair_key]) if pair_key else index)
        target = samples[stage]
        if profiler and pair_key:
            entry = (stage, key)
            id_value = _key(row.get("profilerId", row.get("id", "default")))
            if ids.setdefault(entry, id_value) != id_value:
                raise ValueError(
                    "한 입력에 여러 Profiler가 있습니다. 측정 범위를 하나로 맞추세요."
                )
            if "commitTime" in fields:
                commit = (entry, _number(row["commitTime"]))
                if commit in seen:
                    raise ValueError("같은 입력의 커밋이 중복됩니다.")
                seen.add(commit)
        if key in target and not (profiler and "commitTime" in fields):
            raise ValueError(
                "같은 표본 번호가 중복됩니다. 여러 업데이트라면 actualDuration과 commitTime을 함께 제공하세요."
            )
        target[key] = math.fsum((target.get(key, 0), _number(row[measure])))
    before, after = samples["before"], samples["after"]
    paired = bool(pair_key) and before.keys() == after.keys()
    return (
        list(before.values()),
        [after[key] for key in before] if paired else list(after.values()),
        paired,
        ignored,
    )


def _parse(text):
    if text.startswith(("{", "[")):
        try:
            value = json.loads(text, object_pairs_hook=_fields)
        except (json.JSONDecodeError, RecursionError):
            raise ValueError("올바른 JSON 문서가 아닙니다.") from None
        if isinstance(value, dict):
            if not all(isinstance(value.get(stage), list) for stage in _NAMES):
                raise ValueError("before와 after 측정값 배열을 넣으세요.")
            value = [value["before"], value["after"]]
        if not isinstance(value, list) or len(value) > MAX_ROWS:
            raise ValueError("측정 자료는 10,000행 이내의 배열로 넣으세요.")
        if len(value) == 2 and all(isinstance(group, list) for group in value):
            a, b = value
            if len(a) + len(b) > MAX_ROWS * 2:
                raise ValueError("측정 자료는 버전별 10,000개 이하만 지원합니다.")
            if any(isinstance(x, dict) for x in a + b):
                records = []
                for stage, group in zip(_NAMES, value, strict=True):
                    for row in group:
                        if not isinstance(row, dict) or "version" in row:
                            raise ValueError("버전별 측정 행의 형식을 통일하세요.")
                        records.append({**row, "version": stage})
                return _rows(records)
            return a, b, len(a) == len(b), 0
        return _rows(value)
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        heading = next(reader, [])
        if not 2 <= len(heading) <= 32:
            raise ValueError("CSV의 열 이름과 개수를 확인하세요.")
        rows = []
        for values in reader:
            if not values:
                continue
            if len(values) != len(heading):
                raise ValueError("CSV에 열 개수가 다른 행이 있습니다.")
            rows.append(_fields(zip(heading, values, strict=True)))
            if len(rows) > MAX_ROWS:
                raise ValueError("CSV는 최대 10,000행까지 지원합니다.")
    except csv.Error:
        raise ValueError("올바른 CSV 문서가 아닙니다.") from None
    return _rows(rows)


def _summary(group):
    if not group or len(group) > MAX_ROWS:
        raise ValueError("변경 전후에 각각 1~10,000개 표본이 필요합니다.")
    values = [_number(x) for x in group]
    ordered = sorted(values)
    return {
        "n": len(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(ordered),
        "p95": ordered[math.ceil(0.95 * len(values)) - 1],
        "values": values,
    }


def _delta(before, after):
    if before == 0:
        return None
    delta = 100 * (after - before) / before
    if not math.isfinite(delta):
        raise ValueError("증감률을 계산하기 어려운 범위입니다. 측정 단위를 조정하세요.")
    return delta


def analyze(raw: str, budget: float = 5.0, higher_is_better: bool = False) -> dict:
    """Guard using relative median regression. Positive change means a larger metric."""
    if (
        not isinstance(raw, str)
        or len(raw) > MAX_BYTES
        or len(raw.encode("utf-8")) > MAX_BYTES
    ):
        raise ValueError("CSV 또는 JSON은 1MiB까지만 지원합니다.")
    if type(higher_is_better) is not bool:
        raise ValueError("지표 방향은 불리언 값이어야 합니다.")
    if (
        type(budget) not in (int, float)
        or not 0 <= budget <= 10_000
        or not math.isfinite(budget)
    ):
        raise ValueError("허용 범위는 0~10,000%입니다.")
    text = raw.removeprefix("\ufeff").strip()
    if not text or "\x00" in text:
        raise ValueError("입력 자료가 비어 있거나 잘못된 문자입니다.")
    b, a, paired, ignored = _parse(text)
    before, after = _summary(b), _summary(a)
    change = _delta(before["median"], after["median"])
    warnings = []
    if min(before["n"], after["n"]) < MIN_SAMPLES:
        warnings.append("버전별 표본을 최소 5개씩 확보하세요.")
    if not paired:
        warnings.append(
            "전후 표본이 짝지어지지 않았습니다. 같은 조건의 입력인지 확인하세요."
        )
    if change is None:
        warnings.append("변경 전 중앙값이 0이라 증감률을 계산하지 않았습니다.")
    if warnings:
        verdict = "review"
    else:
        regression = -change if higher_is_better else change
        over = regression > budget and not math.isclose(
            regression, budget, abs_tol=1e-12, rel_tol=1e-12
        )
        verdict = "block" if over else "pass"
    return {
        "before": before,
        "after": after,
        "change": change,
        "budget": budget,
        "verdict": verdict,
        "paired": paired,
        "warnings": warnings,
        "higherIsBetter": higher_is_better,
        "meanChange": _delta(before["mean"], after["mean"]),
        "p95Change": _delta(before["p95"], after["p95"]),
        "method": "median",
        "p95Method": "nearest-rank",
        "excludedMounts": ignored,
    }


def main():
    parser = argparse.ArgumentParser(
        description="전후 측정 자료의 중앙값, 평균, p95 비교"
    )
    parser.add_argument("file", help="UTF-8 CSV·JSON 경로 또는 표준 입력을 위한 -")
    parser.add_argument(
        "--budget", type=float, default=5, help="허용 중앙값 악화율(%%), 기본 5"
    )
    parser.add_argument(
        "--higher-is-better", action="store_true", help="처리량처럼 높을수록 좋은 지표"
    )
    args = parser.parse_args()
    try:
        if args.file == "-":
            content = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with Path(args.file).open("rb") as stream:
                content = stream.read(MAX_BYTES + 1)
        report = analyze(content.decode("utf-8"), args.budget, args.higher_is_better)
    except (OSError, UnicodeError):
        parser.error("UTF-8 입력 파일을 읽을 수 없습니다.")
    except ValueError as e:
        parser.error(str(e))
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    return {"pass": 0, "block": 1, "review": 3}[report["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
