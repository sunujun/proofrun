"""Evaluate saved test results in the local Lab without re-running the projects."""

import argparse
import json
import re
import sys
import time
from functools import partial

from cli import URL
from flow_cli import request as local_request

request = partial(local_request, section="lab")


def source(text):
    key, _, expected = text.partition("=")
    if expected not in ("correctness", "confirm"):
        raise argparse.ArgumentTypeError(
            "기대 결과로 =correctness 또는 =confirm을 붙이세요."
        )
    return key, expected


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="proofrun lab",
        description="저장된 기능 검사에서 다음 점검 추천을 비교합니다. correctness는 기능 오류, confirm은 재확인입니다.",
    )
    parser.add_argument(
        "--run",
        type=source,
        action="append",
        default=[],
        metavar="번호=기대값",
        help="Flow 등의 프로젝트 실행 번호 (작업 번호와 구분)",
    )
    parser.add_argument(
        "--orca",
        type=source,
        action="append",
        default=[],
        metavar="ID=기대값",
        help="Orca 통합 검사 ID (16자리)",
    )
    parser.add_argument(
        "--model",
        action="append",
        choices=("rules", "centroid", "qwen", "qwen2"),
        help="여러 번 지정 가능. 생략 시 rules, centroid",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    sources = []
    for key, expected in args.run:
        if not re.fullmatch("[1-9][0-9]{0,18}", key) or int(key) > 2**63 - 1:
            parser.error("--run에는 프로젝트의 실행 번호를 적어 주세요.")
        sources.append({"run": int(key), "expected": expected})
    for key, expected in args.orca:
        if not re.fullmatch("[a-f0-9]{16}", key):
            parser.error("--orca에는 통합 검사의 id를 적어 주세요.")
        sources.append({"orca": key, "expected": expected})
    if not 1 <= len(sources) <= 100:
        parser.error("--run 또는 --orca로 비교할 실행을 1~100개 지정하세요.")
    seq = request(
        "evidence", {"sources": sources, "models": args.model or ["rules", "centroid"]}
    )["id"]
    if not args.json:
        print(
            f"검증실 · 모델 평가 #{seq} · JS 전송량과 첫 콘텐츠 표시 시간은 미측정\n"
            f"{URL.removesuffix('/api/projects')}/lab.html#eval/{seq}",
            flush=True,
        )
    until = time.monotonic() + 520
    while request(f"runs/{seq}/progress")["status"] == "running":
        if time.monotonic() > until:
            raise SystemExit(f"검증실에서 평가 #{seq} 진행 상태를 확인하세요.")
        time.sleep(0.5)
    report = request(f"runs/{seq}")
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        for item in report["results"]:
            print(
                f"{item['model']}  {item['correct']}/{item['size']} 일치  평균 {item['avgMs']:g}ms"
            )
        if report["error"]:
            print(report["error"], file=sys.stderr)
    return 0 if report["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
