"""Single request/response stream for a local evaluation. No tools, URLs or filesystem paths from cases."""

import json
import sys
from time import perf_counter

from advisor import recommend as rec

PRIORITY_PROMPT = (
    "You match bug reports to follow-up actions. Match the FIRST issue only. "
    "Priorities: P0 > P1 > P2. Changes over 5% are warnings. "
    "If there are no issues, confirm the result. Reply with one letter."
)
PRODUCTION_PROMPT = rec.POLICY


class CountedTokenizer:
    def __init__(self, tokenizer):
        self.tokenizer = tokenizer
        self.count = 0

    def apply_chat_template(self, *args, **kwargs):
        return self.tokenizer.apply_chat_template(*args, **kwargs)

    def encode(self, *args, **kwargs):
        tokens = self.tokenizer.encode(*args, **kwargs)
        self.count += len(tokens)
        return tokens


def percent(value):
    # Preserve boundary values like 5.000001 without padding whole numbers.
    return f"{value:+}".removesuffix(".0")


def priority_evidence(row, metrics):
    # Surface every active check and its severity. Do not ask a small model
    # to compare signed percentages while also choosing among four actions.
    def change(value):
        return "unmeasured" if value is None else f"{percent(value)}%"

    lines = [
        f"Project: {rec.clean(row['title'])}",
        (
            f"Functional checks: {'FAILED' if row['failed'] else 'passed'}. "
            f"JS change: {change(row['js'])}. FCP change: {change(row['latency'])}."
        ),
    ]
    issues = []
    if row["failed"]:
        issues.append("P0 CRITICAL: Functional tests FAILED")
    for priority, metric in enumerate(metrics, 1):
        if metric["status"] == "warn":
            topic = rec.METRIC_TERMS[metric["id"]]
            issues.append(f"P{priority} WARNING: {topic} increased")
    if issues:
        lines.append("Issues (most urgent first):\n" + "\n".join(issues))
    elif metrics:
        lines.append(
            "No issues. The performance measurements need more samples to confirm the result."
        )
    else:
        lines.append("No test failures. Repeat the checks to confirm the result.")
    return "\n".join(lines)


def run(engine, req):
    model = req["model"]
    if model not in ("qwen", "qwen2"):
        raise ValueError("invalid prompt")
    row = req["input"]
    if set(row) != {"title", "failed", "js", "latency"}:
        raise ValueError("unexpected input field")
    if (row["js"] is None) != (row["latency"] is None):
        raise ValueError("expected both performance changes or neither")
    begin = perf_counter()
    engine.tokenizer.count = 0
    metrics = []
    for name, key, label, unit in [
        ("js", "scriptBytes", "JavaScript 전송량", "B"),
        ("latency", "fcpMs", "첫 콘텐츠 표시", "ms"),
    ]:
        val = row[name]
        if val is None:
            continue
        metrics.append(
            {
                "id": key,
                "label": label,
                "unit": unit,
                "before": 10000,
                "after": round(10000 + val * 100, 6),
                "change": val,
                "status": "warn" if val > 5 else "pass",
            }
        )
    payload = {
        "scenario": row["title"],
        "checks": [{"label": "기능 검사", "passed": not row["failed"]}],
        "metrics": metrics,
        "choices": req["choices"],
    }
    ids, options, evidence = rec.prepare(payload)
    if model == "qwen2":
        evidence = priority_evidence(row, metrics)
    # This single-threaded worker reuses one advisor for both variants.
    previous_policy = rec.POLICY
    try:
        rec.POLICY = PRODUCTION_PROMPT if model == "qwen" else PRIORITY_PROMPT
        scores = engine.scores(options, evidence)
    finally:
        rec.POLICY = previous_policy
    return {
        "choice": ids[max(range(len(ids)), key=scores.__getitem__)],
        "ms": round((perf_counter() - begin) * 1000, 2),
        "tokens": engine.tokenizer.count,
    }


def main():
    engine = rec.Advisor()
    engine.tokenizer = CountedTokenizer(engine.tokenizer)
    for data in sys.stdin.buffer:
        if len(data) > 16384:
            raise ValueError("request too long")
        print(json.dumps(run(engine, json.loads(data))), flush=True)


if __name__ == "__main__":
    main()
