"""Local task updates for coding agents. Review and approval stay in the UI."""

import argparse
import json
import math
import sys
import time
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit

import cli


def request(path, body=None, *, section="flow"):
    # Connect directly to the local service. Task notes must not follow redirects.
    connection = HTTPConnection("127.0.0.1", urlsplit(cli.URL).port, timeout=35)
    try:
        connection.request(
            "POST" if body is not None else "GET",
            f"/api/{section}/" + path,
            json.dumps(body) if body is not None else None,
            {"Content-Type": "application/json", "X-Proofrun": "local"},
        )
        response = connection.getresponse()
        result = json.load(response)
        if response.status != 200:
            detail = result.get("detail")
            if isinstance(detail, list) and detail:
                field = detail[0].get("loc", [""])[-1]
                if field == "files":
                    raise SystemExit(
                        "담당 파일은 프로젝트 안의 상대 경로로 지정하세요."
                    )
                raise SystemExit(f"입력 항목을 확인하세요. {field}")
            raise SystemExit(
                detail
                if isinstance(detail, str)
                else f"요청을 확인하세요. HTTP {response.status}"
            )
        return result
    except (OSError, ValueError, HTTPException):
        raise SystemExit("Proofrun 서버와 PROOFRUN_PORT 설정을 확인하세요.") from None
    finally:
        connection.close()


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="proofrun flow",
        description="로컬 작업 기록과 검증. 승인은 웹에서 진행하세요.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="작업 목록과 겹친 파일을 JSON으로 조회")
    show = commands.add_parser(
        "show", help="작업 한 건의 상태와 최근 검증 결과를 JSON으로 조회"
    )
    show.add_argument("id", type=int)
    add = commands.add_parser("add", help="등록된 프로젝트에서 작업 시작")
    add.add_argument("project")
    add.add_argument("label")
    update = commands.add_parser("update", help="작업 기록과 사용량 갱신")
    update.add_argument("id", type=int)
    update.add_argument("--label")
    update.add_argument(
        "--auto-files",
        action="store_true",
        help="담당 파일을 Git 변경 파일 자동 감지로 되돌리기",
    )
    for command in (add, update):
        command.add_argument("--role")
        command.add_argument("--status", choices=("todo", "working"))
        command.add_argument("--notes")
        command.add_argument(
            "--file",
            dest="files",
            action="append",
            help="프로젝트 상대 경로. 여러 개는 반복 지정",
        )
        command.add_argument("--tokens", type=int, help="누적 사용 토큰 수")
        command.add_argument(
            "--cost-usd", dest="costUsd", type=float, help="누적 비용(USD)"
        )
    check = commands.add_parser("check", help="작업 폴더 검증 후 결과 JSON 출력")
    check.add_argument("id", type=int)
    for command in (update, check):
        command.add_argument(
            "--if-updated",
            dest="expectedUpdated",
            help="show에서 확인한 updated 값과 같은 경우에만 실행",
        )
    retro = commands.add_parser("retro", help="회고를 Markdown으로 출력")
    retro.add_argument("project", nargs="?", default=".")
    retro.add_argument("--days", type=int, default=7)
    retro.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if getattr(args, "id", 1) < 1:
        parser.error("작업 번호는 1 이상이어야 합니다.")
    if not 1 <= getattr(args, "days", 7) <= 90:
        parser.error("비교 기간은 1~90일입니다.")
    cost = getattr(args, "costUsd", None)
    if cost is not None and (not math.isfinite(cost) or not 0 <= cost <= 10**8):
        parser.error("누적 비용은 0~100000000 USD 범위의 숫자로 입력하세요.")
    if not 0 <= (getattr(args, "tokens", None) or 0) <= 10**13:
        parser.error("누적 토큰은 0~10000000000000 범위의 정수로 입력하세요.")
    if args.command == "list":
        result = request("tasks")
    elif args.command == "show":
        result = request(f"tasks/{args.id}")
    elif args.command == "retro":
        key = cli.find(args.project)
        result = request(f"retro{key}?days={args.days}")
        if not args.json:
            print(result["markdown"])
            return 0
    elif args.command == "check":
        guard = (
            {"expectedUpdated": args.expectedUpdated}
            if args.expectedUpdated is not None
            else {}
        )
        job = request(f"tasks/{args.id}/check", guard)["job"]
        while True:
            row = request(f"tasks/{args.id}")
            if not row or row["job"] != job:
                raise SystemExit(
                    "검증 도중 작업이 변경됐습니다. 웹에서 기록을 확인하세요."
                )
            if row["status"] != "checking":
                print(json.dumps(row, ensure_ascii=False))
                if row["status"] == "failed" and row["verdict"] == "pass":
                    return 3  # Passing tests for a different or outdated checkout.
                return {"pass": 0, "block": 1, "review": 2}.get(row["verdict"], 3)
            time.sleep(0.5)
    else:
        body = {
            k: v
            for k, v in vars(args).items()
            if k not in {"command", "id"} and v is not None
        }
        if args.command == "add":
            body["project"] = cli.find(args.project).lstrip("/")
            body.setdefault("status", "working")
            result = request("tasks", body)
        else:
            if body.pop("auto_files", False):
                if "files" in body:
                    parser.error("--auto-files와 --file은 함께 사용할 수 없습니다.")
                body["files"] = []
            if not body.keys() - {"expectedUpdated"}:
                parser.error("갱신할 항목을 지정하세요.")
            result = request(f"tasks/{args.id}", body)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
