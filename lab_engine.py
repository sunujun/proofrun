"""Offline advisor evaluation. Labels live with snapshots, never with model inputs."""

from math import asinh, dist
from statistics import mean
from time import perf_counter

LABELS = {
    "correctness": "기능 오류",
    "bundle": "JS 전송량",
    "latency": "응답 지연",
    "confirm": "재확인",
}

# A compact, versioned challenge set, not accuracy on production traffic.
# Explicit synthetic labels in the order defined above. Neither model nor rules
# generate the labels. First 3 groups are also available as a fast check.
SEED = [
    # issue                         failed test + ...     JS issue   latency     healthy
    ("새 카드 저장", (15, 11), (15, 0), (-7, 16.7), (-10, -5)),
    ("공유 링크 열기", (0, 0), (5.1, 5), (5, 5.1), (5, 5)),
    ("첨부 파일 내려받기", (-4, -20), (7.8, 45), (2, 8), (0, 0)),
    ("보드 필터 해제", (0, 51), (30, 12), (-10, 15), (1, -1)),
    ("초대 메일 발송", (-10, -10), (11, -4), (0, 29), (-5, -1)),
    ("다중 선택", (-40, 3), (8, 66), (-8, 35), (-70, -8)),
    ("비공개 댓글 등록", (9, 10), (64, 44), (3, 6.5), (3, 0)),
    ("주문 내역 검색", (5, 5), (6, -18), (-50, 19), (0, 4.9)),
    ("휴지통 복원", (5.1, 0), (10, 1), (-4, 21), (5, -4)),
    ("드래그로 카드 이동", (-3, 22), (37, 0), (1, 17), (2, 3)),
    ("테마 변경", (-9, 12), (7, 7), (-18, 20), (-28, -3)),
    ("분할 결제", (100, 30), (72, 122), (5, 200), (3.8, 3.4)),
    ("검색어 자동 완성", (25, -3), (22, 29), (-18, 7), (-8, 5)),
    ("접근 권한 변경", (3, 14), (8, 55), (5, 9), (4, 5)),
    ("지도 확대", (-12, 75), (35, 35), (4, 30), (-17, 4.8)),
    ("실시간 메모 병합", (-44, 11), (23, 14), (-2, 5.3), (-1, 1)),
    ("메시지 전송 취소", (1, 0), (5.5, -26), (-3, 106), (2.3, 3.4)),
    ("로컬 파일 가져오기", (-11, -21), (13, 56), (0, 14), (-45, 0)),
    ("언어 설정 저장", (0, 4), (41, -3), (-14, 8), (-90, -40)),
    ("파일 업로드", (-14, 5), (17, 8), (-11, 5.4), (1, 1)),
    ("차트 범례 전환", (-30, -1), (7.8, -57.7), (0.5, 17), (-40, 5)),
    ("배너 닫기", (76, -2), (18, 28), (2.8, 10), (1.1, -24)),
    ("알림에서 화면 이동", (22, 2), (15, 27), (-5, 13), (-0.5, 3.1)),
    ("표의 열 고정", (3, 5.8), (6, 11.5), (4.8, 5.5), (4.99, -2)),
    ("일정 복제", (-3, 5), (5.01, 5.01), (-23, 5.01), (4.99, 4.99)),
]


def seeds():
    # Stored per case so that manual relabeling survives a restart.
    for i, (title, f, b, l, c) in enumerate(SEED):
        for j, (failed, expected, (js, latency)) in enumerate(
            [
                (True, "correctness", f),
                (False, "bundle", b),
                (False, "latency", l),
                (False, "confirm", c),
            ]
        ):
            yield (i * 4 + j + 1, title, failed, js, latency, expected)


# Independent small training set for a nearest-centroid baseline. A signed
# log-like transform keeps 100% regressions from dominating the failure flag.
_TRAINING = {
    "correctness": [
        (1, -6, 3),
        (1, 33, 9),
        (1, 6, 78),
        (1, 0.1, 1.2),
        (1, -15, -1),
        (1, 53, 7),
    ],
    "bundle": [
        (0, 9.5, -5),
        (0, 16, 3),
        (0, 25, 8),
        (0, 13, 24),
        (0, 60, 12),
        (0, 11, 45),
    ],
    "latency": [
        (0, 0.2, 12),
        (0, 2, 15),
        (0, -4, 11),
        (0, 1, 33),
        (0, -15, 27),
        (0, 3, 55),
    ],
    "confirm": [
        (0, 1, -2),
        (0, -8, -3),
        (0, 3, 4),
        (0, -10, 2),
        (0, 0.2, 0.1),
        (0, 4.8, -5),
    ],
}


def features(failed, js, latency):
    return (8 * failed, asinh(js / 10), asinh(latency / 10))


CENTERS = {
    k: tuple(mean(col) for col in zip(*(features(*r) for r in examples)))
    for k, examples in _TRAINING.items()
}


def classify(model, row):
    if model == "rules":
        if row["failed"]:
            return "correctness"
        if row["js"] is not None and row["js"] > 5:
            return "bundle"
        if row["latency"] is not None and row["latency"] > 5:
            return "latency"
        return "confirm"
    if model != "centroid":
        raise ValueError("unknown algorithm")
    if row["js"] is None and row["latency"] is None:
        # No timings in test reports. Compare only observed dimensions, and
        # never break a tie between three "passed" classes in insertion order.
        return min(
            ("correctness", "confirm"),
            key=lambda k: abs(8 * row["failed"] - CENTERS[k][0]),
        )
    query = features(row["failed"], row["js"], row["latency"])
    return min(CENTERS, key=lambda k: dist(query, CENTERS[k]))


def inference_input(row):
    item = {k: row[k] for k in ("title", "failed", "js", "latency")}
    if row["js"] is None:
        item["title"] = "기능 검사"
    return item


def predict(model, row):
    start = perf_counter()
    result = classify(model, inference_input(row))
    return {
        "choice": result,
        "ms": round((perf_counter() - start) * 1000, 4),
        "tokens": None,
    }


def pct(a, b):
    return round(a / b * 100, 2) if b else 0.0


def evaluate(model, cases, predictions):
    if not cases or [c["id"] for c in cases] != [p["id"] for p in predictions]:
        raise ValueError("case and prediction IDs must match")
    matrix = {label: dict.fromkeys(LABELS, 0) for label in LABELS}
    for c, p in zip(cases, predictions):
        matrix[c["expected"]][p["choice"]] += 1
    classes = []
    f1s = []
    for key, row in matrix.items():
        support = sum(row.values())
        predicted = sum(r[key] for r in matrix.values())
        tp = row[key]
        if support or predicted:
            f1s.append(2 * tp / (support + predicted))
        classes.append(
            {
                "id": key,
                "precision": pct(tp, predicted),
                "recall": pct(tp, support),
                "f1": pct(2 * tp, support + predicted),
                "support": support,
                "predicted": predicted,
            }
        )
    correct = sum(matrix[k][k] for k in LABELS)
    ms = sum(p["ms"] for p in predictions)
    tokens = (
        sum(p["tokens"] for p in predictions)
        if all(p["tokens"] is not None for p in predictions)
        else None
    )
    return {
        "model": model,
        "accuracy": pct(correct, len(cases)),
        "macroF1": round(mean(f1s) * 100, 2),
        "correct": correct,
        "size": len(cases),
        "avgMs": round(ms / len(cases), 4),
        "totalMs": round(ms, 4),
        "tokens": tokens,
        "classes": classes,
        "confusion": matrix,
        "predictions": predictions,
    }
