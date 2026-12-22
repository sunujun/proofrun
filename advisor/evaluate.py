"""Check guardrails and run local inference on synthetic reports with explicit labels."""
from time import monotonic

from recommend import Advisor, prepare

CHOICES = [
    {"id": "correctness", "text": "실패한 기능 테스트부터 재현하세요."},
    {"id": "bundle", "text": "긴 목록에 쓰는 모듈이 초기 번들에 포함되는지 확인하세요."},
    {"id": "latency", "text": "느린 네트워크에서 첫 화면과 실시간 연결을 따로 측정하세요."},
    {"id": "confirm", "text": "같은 조건에서 표본을 더 모아 결과를 확인하세요."},
]
JS = {"id": "scriptBytes", "label": "JavaScript 전송량", "before": 100, "after": 115, "unit": "B", "change": 15, "status": "warn"}
FCP = {"id": "fcpMs", "label": "첫 콘텐츠 표시", "before": 150, "after": 175, "unit": "ms", "change": 16.7, "status": "warn"}
CLEAN = dict(JS, status="pass", before=100, after=90, change=-10)


def case(metrics, passed=True):
    return {
        "scenario": "1,000개 카드 보드",
        "checks": [{"label": "새 카드 저장", "passed": passed}],
        "metrics": metrics,
        "choices": CHOICES,
    }


def evaluate():
    for invalid in [
        dict(case([JS]), choices=[CHOICES[0], CHOICES[0]]),
        dict(case([JS]), checks=[], metrics=[]),
        case([JS], "false"),
    ]:
        try:
            prepare(invalid)
        except ValueError:
            continue
        raise AssertionError("Invalid input accepted")
    reports = [
        ("bundle", case([JS])),
        ("correctness", case([JS], False)),
        ("latency", case([FCP])),
        ("confirm", case([CLEAN])),
        ("correctness", case([], False)),
        ("bundle", dict(case([JS]), choices=CHOICES[1:] + CHOICES[:1])),
    ]
    start = monotonic()
    advisor = Advisor()
    successes = 0
    for expected, report in reports:
        result = advisor.choose(report)
        prediction = result["choice"]
        assert prediction in {c["id"] for c in report["choices"]}
        successes += int(prediction == expected)
        print(f"expected={expected:<12}  observed={prediction}")
    print(f"{successes}/{len(reports)} local fixture checks passed in {monotonic() - start:.2f}s")
    return int(successes != len(reports))


if __name__ == "__main__":
    raise SystemExit(evaluate())
