"""Rank a bounded set of next checks. Never change the release decision or its metrics."""
from __future__ import annotations

import json
import os
import string
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
MODEL = "Qwen3-0.6B · 4bit"
os.environ.update(
    HF_HOME=str(ROOT / ".hf"),
    HF_HUB_OFFLINE="1",
    HF_HUB_DISABLE_TELEMETRY="1",
    TOKENIZERS_PARALLELISM="false",
    TRANSFORMERS_OFFLINE="1",
)

# Short descriptions disambiguate Korean action labels for a small multilingual model.
ACTIONS = {
    "correctness": "Reproduce and fix failed functional tests.",
    "bundle": "Inspect the initial JS bundle and its dependencies for extra JavaScript bytes.",
    "latency": "Measure slow loading time and real-time connection latency on a throttled network.",
    "confirm": "Repeat measurement to confirm the result when no issues are reported.",
}
METRIC_TERMS = {
    "scriptBytes": "JS bundle size in JavaScript bytes",
    "fcpMs": "first contentful paint latency",
    "liveMs": "real-time connection latency",
    "loadMs": "page loading time",
    "dom": "DOM element count",
    "cards": "initial card count",
    "fontBytes": "web font bytes",
}
POLICY = """You match a bug report to a follow-up action. Choose the action with the same topic as the report. Reply with only its letter."""


def clean(value: Any, size: int = 120) -> str:
    return " ".join(str(value).replace("<", "").replace(">", "").split())[:size]


def prepare(payload: dict[str, Any]):
    choices = payload["choices"]
    if not isinstance(choices, list) or not 2 <= len(choices) <= 6:
        raise ValueError("expected 2 to 6 action choices")
    ids = [c["id"] for c in choices]
    if any(not isinstance(k, str) or not k or len(k) > 64 for k in ids) or len(set(ids)) != len(ids):
        raise ValueError("invalid choice IDs")
    labels = [clean(c["text"]) for c in choices]
    if not all(labels):
        raise ValueError("empty action label")
    options = [f"{ACTIONS.get(k, '')} {label}".strip() for k, label in zip(ids, labels)]
    metrics, checks = payload["metrics"], payload["checks"]
    if not isinstance(metrics, list) or not isinstance(checks, list) or len(metrics) > 12 or len(checks) > 48:
        raise ValueError("invalid measurement shape")
    if not metrics and not checks:
        raise ValueError("empty evidence")
    if any(type(c.get("passed")) is not bool for c in checks):
        raise ValueError("expected boolean test results")
    failures = [clean(c["label"], 50) for c in checks if not c["passed"]]
    alerts = [m for m in metrics if m["status"] != "pass"]
    lines = [f"Project: {clean(payload['scenario'])}"]
    # Keep the prompt on the highest-priority evidence. Tests override timing warnings.
    if failures:
        lines.append("CRITICAL: Functional tests FAILED: " + ", ".join(failures[:5]))
    elif alerts:
        lines.append("Observed problem:")
        for m in alerts:
            lines.append(
                clean(f"{METRIC_TERMS.get(m['id'],m['id'])} {m['label']} ({m['unit']}): {m['before']} -> {m['after']} ({m['change']}%), {m['status']}")
            )
    else:
        lines.append("No issues. The performance measurements need more samples to confirm the result.")
    return ids, options, "\n".join(lines)


class Advisor:
    def __init__(self):
        import mlx.core as mx
        from mlx_lm import load

        if not (ROOT / "weights" / "model.safetensors").is_file():
            raise RuntimeError("model weights are missing")
        self.mx = mx
        self.model, self.tokenizer = load(str(ROOT / "weights"), trust_remote_code=False)
        letters = string.ascii_uppercase[:6]
        tokens = [self.tokenizer.encode(x, add_special_tokens=False) for x in letters]
        if not all(len(t) == 1 for t in tokens):
            raise RuntimeError("labels must be single tokens")
        self.tokens = [t[0] for t in tokens]

    def scores(self, options: list[str], evidence: str) -> list[float]:
        # Rotate action labels so that each option occupies every letter once.
        size = len(options)
        totals = [0.0] * size
        for rotation in range(size):
            order = [(i + rotation) % size for i in range(size)]
            actions = "\n".join(f"{string.ascii_uppercase[i]}. {options[k]}" for i, k in enumerate(order))
            prompt = self.tokenizer.apply_chat_template(
                [{"role": "system", "content": POLICY},
                 {"role": "user", "content": f"{evidence}\n\nWhich action addresses the current issue?\n{actions}\nAnswer only one letter."}],
                tokenize=False, add_generation_prompt=True, enable_thinking=False
            )
            inputs = self.tokenizer.encode(prompt, add_special_tokens=False)
            if len(inputs) > 2048:
                raise ValueError("prompt exceeds local context budget")
            logits = self.model(self.mx.array([inputs]))[0, -1, self.tokens[:size]]
            for pos, value in enumerate(self.mx.softmax(logits.astype(self.mx.float32)).tolist()):
                totals[order[pos]] += value / size
        return totals

    def choose(self, payload: dict[str, Any]) -> dict[str, str]:
        ids, options, evidence = prepare(payload)
        scores = self.scores(options, evidence)
        return {"choice": ids[max(range(len(ids)), key=scores.__getitem__)], "model": MODEL}


def main():
    import sys
    try:
        raw = sys.stdin.buffer.read(16385)
        if len(raw) > 16384:
            raise ValueError("request too large")
        payload = json.loads(raw)
        prepare(payload)
        print(json.dumps(Advisor().choose(payload), ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001 - the subprocess reports failure without diagnostics
        print("Local advisor unavailable: " + type(exc).__name__, file=sys.stderr)
        return 1
    return 0
