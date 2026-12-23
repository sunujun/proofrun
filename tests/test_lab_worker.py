"""Exercise both advisor prompts without requiring MLX or model weights."""

from types import SimpleNamespace

import pytest

import lab_worker as worker
import review


def request(model="qwen2", **fields):
    return {
        "model": model,
        "choices": [{"id": k, "text": v} for k, v in review.OPTIONS.items()],
        "input": {
            "title": "필터 변경",
            "failed": False,
            "js": 5,
            "latency": 5,
            **fields,
        },
    }


class RecordingEngine:
    def __init__(self):
        self.tokenizer = SimpleNamespace(count=0)

    def scores(self, options, evidence):
        self.prompt = worker.rec.POLICY
        self.evidence = evidence
        self.tokenizer.count += 112
        # Pick a deliberately low-priority choice to catch any override.
        return [float(i) for i in range(len(options))]


def test_priority_keeps_overlapping_warnings_but_never_overrides_model():
    engine = RecordingEngine()
    prediction = worker.run(engine, request(failed=True, js=7.5, latency=35))
    assert engine.prompt == worker.PRIORITY_PROMPT
    assert worker.rec.POLICY == worker.PRODUCTION_PROMPT
    text = engine.evidence
    assert text.index("P0") < text.index("P1") < text.index("P2")
    assert "+7.5%" in text and "+35%" in text
    assert prediction["choice"] == "confirm" and prediction["tokens"] == 112
    worker.run(engine, request("qwen", failed=True, js=7.5, latency=35))
    assert engine.prompt == worker.PRODUCTION_PROMPT
    assert "FAILED" in engine.evidence and "P1" not in engine.evidence


def test_priority_marks_only_changes_strictly_above_five_percent():
    engine = RecordingEngine()
    worker.run(engine, request(js=5, latency=5.000001))
    assert "P1" not in engine.evidence and "P2" in engine.evidence
    assert "+5.000001%" in engine.evidence
    worker.run(engine, request(js=-12, latency=5))
    assert "No issues" in engine.evidence and "WARNING" not in engine.evidence


@pytest.mark.parametrize("model", ["qwen", "qwen2"])
def test_test_only_evidence_preserves_missing_performance_data(model):
    engine = RecordingEngine()
    for failed in (False, True):
        worker.run(engine, request(model, failed=failed, js=None, latency=None))
        assert ("FAILED" in engine.evidence) == failed
        assert "%" not in engine.evidence
        if model == "qwen2":
            assert engine.evidence.count("unmeasured") == 2
            assert "WARNING" not in engine.evidence
    with pytest.raises(ValueError, match="both performance"):
        worker.run(engine, request(model, js=None))
    with pytest.raises(ValueError, match="unexpected input"):
        worker.run(engine, request(model, expected="latency"))
