"""Thin local client. The server never accepts shell command strings."""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import handoff


def local_url(port):
    if not re.fullmatch("[1-9][0-9]{0,4}", port) or int(port) > 65535:
        raise SystemExit("PROOFRUN_PORT에는 1~65535 범위의 포트 번호를 입력하세요.")
    return f"http://127.0.0.1:{port}/api/projects"


URL = local_url(os.environ.get("PROOFRUN_PORT") or "4598")
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(suffix="", body=None):
    req = urllib.request.Request(
        URL + suffix,
        headers={"X-Proofrun": "local", "Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with LOCAL.open(req, timeout=35) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        try:
            detail = json.load(err).get("detail", "요청 실패")
        except (ValueError, AttributeError):
            detail = f"Proofrun 서버와 포트를 확인하세요. HTTP {err.code}"
        raise SystemExit("오류 · " + str(detail)) from None
    except ValueError:
        raise SystemExit("Proofrun 서버가 맞는지 확인하세요. " + URL) from None
    except (urllib.error.URLError, TimeoutError):
        raise SystemExit(
            f"로컬 서버({URL})에 연결할 수 없습니다. 포트를 확인하고 실행하세요. "
            + str(Path(__file__).with_name("start.sh"))
        ) from None


def find(project):
    rows = api()["projects"]
    path = Path(project).expanduser().resolve()
    # Never let a label named "." redirect a run for the caller's current directory.
    explicit_path = project in (".", "..", "~") or "/" in project
    matches = [
        r
        for r in rows
        if path == Path(r["path"]).expanduser()
        or (not explicit_path and project in (r["key"], r["label"]))
    ]
    if len(matches) != 1:
        raise SystemExit("등록된 ID나 경로를 지정하세요. proofrun list로 확인합니다.")
    return "/" + matches[0]["key"]


def result(d):
    c = d["counts"]
    print(
        f"#{d['id']}  {d['verdict'].upper()}  {d['engine']}  {d['ref']}   "
        f"통과 {c['passed']}/{c['total']}  실패 {c['failed']}  건너뜀 {c['skipped']}  {d['durationMs']}ms"
    )
    if d.get("repeat", 1) > 1 and d["verdict"] != "error":
        print(f"반복 {d['repeat']}회  결과가 달라진 검사 {d.get('unstable', 0)}건")
    if "error" in d:
        print(d["error"])
    for test in d["tests"]:
        if test["status"] == "failed":
            print(test["file"], test["name"], test.get("message", ""))
    if d.get("delta"):
        print("기준과 비교", d["delta"])


def wait(job):
    while True:
        info = api("/jobs/" + job)
        if "run" in info:
            return info["run"]
        if "error" in info:
            raise SystemExit(info["error"])
        time.sleep(0.55)


def _arguments(argv):
    parser = argparse.ArgumentParser(
        prog="proofrun",
        description="Proofrun 로컬 프로젝트 검증",
        epilog="독립 실행 도구 · proofrun perf <CSV 또는 JSON> / proofrun locale <폴더> <기준 파일> <비교 파일>",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="등록된 프로젝트 목록")
    add = sub.add_parser(
        "add",
        help="신뢰하는 로컬 프로젝트 등록",
        description="등록한 프로젝트의 테스트는 현재 사용자 권한으로 실행됩니다. 신뢰하는 폴더만 등록하세요.",
    )
    add.add_argument("folder", nargs="?", default=".")
    add.add_argument("--name")
    add.add_argument(
        "--engine",
        choices=("auto", "vitest", "jest", "node", "pytest", "unittest"),
        default="auto",
    )
    for name, caption in {
        "run": "테스트 실행",
        "history": "실행 기록 목록",
        "baseline": "비교 기준 선택",
        "show": "실행 결과 확인",
        "watch": "파일 변경 시 자동 검사 설정",
        "draft": "저장된 실행 기록으로 로컬 Markdown 초안 작성",
    }.items():
        cmd = sub.add_parser(name, help=caption)
        cmd.add_argument(
            "project",
            nargs="?",
            default=".",
            help="등록된 ID, 이름 또는 경로 (기본값은 현재 폴더)",
        )
        if name == "run":
            cmd.add_argument("--head", action="store_true", help="마지막 커밋 검사")
            cmd.add_argument(
                "--repeat",
                type=int,
                choices=range(1, 6),
                default=1,
                help="같은 버전을 검사할 횟수",
            )
        if name == "watch":
            cmd.add_argument(
                "mode",
                choices=("on", "off"),
                help="현재 서버 세션에서 변경 감시 켜기 또는 끄기",
            )
        if name == "draft":
            cmd.add_argument(
                "--kind",
                choices=("pr", "agent"),
                default="pr",
                help="PR 초안 또는 코딩 에이전트 요청서",
            )
            cmd.add_argument(
                "--include-names",
                action="store_true",
                help="경로와 테스트 이름 일부 포함. 공유 전 검토하세요.",
            )
        if name in ("run", "show"):
            cmd.add_argument("--json", action="store_true")
        if name in ("baseline", "show", "draft"):
            cmd.add_argument(
                "--id",
                type=int,
                required=name == "baseline",
                help="기준 해제는 0"
                if name == "baseline"
                else "실행 번호 (기본값은 최신 기록)",
            )
    args = parser.parse_args(argv)
    if getattr(args, "id", None) is not None and args.id < (
        0 if args.cmd == "baseline" else 1
    ):
        parser.error(
            "실행 번호를 확인하세요. 0은 비교 기준 해제에만 사용할 수 있습니다."
        )
    return args


def main(argv=None):
    args = _arguments(argv)
    if args.cmd == "list":
        projects = api()["projects"]
        if not projects:
            print(
                "등록된 프로젝트가 없습니다. proofrun add <프로젝트 폴더>로 시작하세요."
            )
        for row in projects:
            print(row["key"], row["label"], row["engine"], row["path"])
        return 0
    if args.cmd == "add":
        reg = api(
            "",
            {
                "folder": str(Path(args.folder).expanduser().resolve()),
                "label": args.name,
                "engine": args.engine,
                "trusted": True,
            },
        )
        print("등록 완료", reg["key"])
        return 0
    prefix = find(args.project)
    if args.cmd == "history":
        for row in api(prefix)["history"]:
            print(
                row["id"],
                row["created"][:19],
                row["ref"],
                row["verdict"],
                row["counts"],
            )
        return 0
    if args.cmd == "baseline":
        print(api(prefix + "/baseline", {"number": args.id or None}))
        return 0
    if args.cmd == "watch":
        enabled = args.mode == "on"
        state = api(prefix + "/watch", {"enabled": enabled})
        if (prefix[1:] in state["watching"]) != enabled:
            raise SystemExit(
                "변경 감시 설정을 확인할 수 없습니다. 프로젝트 상태를 확인하세요."
            )
        print("변경 감시 켜짐" if enabled else "변경 감시 꺼짐")
        return 0
    if args.cmd == "run":
        job = api(
            prefix + "/run",
            {"ref": "HEAD" if args.head else "worktree", "repeat": args.repeat},
        )
        number = wait(job["job"])
    elif args.id is not None:
        number = args.id
    else:
        history = api(prefix)["history"]
        if not history:
            raise SystemExit("실행 기록이 없습니다.")
        number = history[0]["id"]
    report = api(prefix + "/runs/" + str(number))
    if args.cmd == "draft":
        try:
            sys.stdout.write(handoff.render(report, args.kind, args.include_names))
        except ValueError as err:
            raise SystemExit(str(err)) from None
        return 0
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        result(report)
    if args.cmd == "run":
        return {"pass": 0, "block": 1, "review": 2, "error": 3}[report["verdict"]]
    return 0


if __name__ == "__main__":
    sys.exit(main())
