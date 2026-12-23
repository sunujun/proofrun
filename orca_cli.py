"""Manage local Orca worktrees and check them through the Proofrun server."""

import argparse
import json
import re
import subprocess
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlsplit

import cli


def request(suffix="", body=None):
    # Send local filesystem paths to loopback only. Do not use a proxy or follow redirects.
    conn = HTTPConnection(
        "127.0.0.1", urlsplit(cli.URL).port, timeout=600 if suffix == "/check" else 35
    )
    try:
        conn.request(
            "POST" if body is not None else "GET",
            "/api/orca" + suffix,
            json.dumps(body) if body is not None else None,
            {"X-Proofrun": "local", "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status == 204:
            return {}
        data = json.load(response)
        if not 200 <= response.status < 300:
            detail = data.get("detail") if isinstance(data, dict) else None
            if isinstance(detail, list) and detail:
                detail = "입력 항목을 확인하세요. " + str(
                    detail[0].get("loc", [""])[-1]
                )
            raise ValueError(
                detail
                if isinstance(detail, str)
                else f"요청을 확인하세요. HTTP {response.status}"
            )
        return data
    except TimeoutError:
        raise ValueError(
            "응답을 기다리는 시간이 지났습니다. 다시 실행하기 전에 웹에서 검증 기록을 확인하세요."
        ) from None
    except (OSError, json.JSONDecodeError, HTTPException):
        raise ValueError(
            "Proofrun 서버를 ./start.sh 로 시작하고 PROOFRUN_PORT 설정을 확인하세요."
        ) from None
    finally:
        conn.close()


class SelectionError(ValueError):
    """The requested paths do not identify a usable set of worktrees."""


def _path(value):
    return Path(value).expanduser().resolve()


def _trees(groups):
    for group in groups:
        for tree in group["trees"]:
            yield group, tree


def _match(groups, value):
    path = _path(value)
    matches = [
        (group, tree)
        for group, tree in _trees(groups)
        if _path(tree["path"]) == path or tree["id"] == value
    ]
    if len(matches) != 1:
        raise SelectionError(
            f"연결한 경로나 ID를 확인하세요. {value} (proofrun orca list)"
        )
    return matches[0]


def _git_folder(root):
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            ],
            text=True,
            capture_output=True,
            timeout=4,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return _path(result.stdout.rstrip("\n"))


def _selection(groups, values):
    if values:
        selected = [_match(groups, value) for value in values]
    else:
        # Nested projects can have multiple registrations. Prefer the closest
        # linked root and only fall back to Git when the caller is outside it.
        cwd = Path.cwd().resolve()
        roots = [
            (_path(tree["path"]), group)
            for group, tree in _trees(groups)
            if cwd.is_relative_to(_path(tree["path"]))
        ]
        if roots:
            group = max(roots, key=lambda item: len(item[0].parts))[1]
        else:
            common = _git_folder(cwd)
            candidates = {
                group["id"]: group
                for group, tree in _trees(groups)
                if common and _git_folder(_path(tree["path"])) == common
            }
            if len(candidates) != 1:
                raise SelectionError(
                    "현재 프로젝트를 특정할 수 없습니다. 검증할 경로나 ID를 두 개 이상 지정하세요."
                )
            group = next(iter(candidates.values()))
        selected = [(group, tree) for tree in group["trees"]]
    if not 2 <= len(selected) <= 6:
        raise SelectionError("같은 저장소에서 검증할 작업 폴더를 2~6개 지정하세요.")
    if len({group["id"] for group, _ in selected}) != 1:
        raise SelectionError(
            "같은 저장소에 연결된 작업 폴더만 함께 검증할 수 있습니다."
        )
    keys = [tree["id"] for _, tree in selected]
    if len(set(keys)) != len(keys):
        raise SelectionError("같은 작업 폴더를 중복 지정했습니다.")
    return {"repo": selected[0][0]["id"], "trees": keys}


def _line(value):
    # Names and test diagnostics can include terminal control sequences.
    return "".join(c if c.isprintable() else " " for c in str(value))


def _list(groups, as_json, note):
    from orca_bridge import discover

    available, live = discover()
    if as_json:
        print(
            json.dumps(
                {
                    "available": available,
                    "worktrees": live,
                    "groups": groups,
                    "note": note,
                },
                ensure_ascii=False,
            )
        )
        return
    print(
        "Orca 작업 폴더"
        if available
        else "Orca 연결 대기 중 · 연결한 작업 폴더는 검증할 수 있습니다."
    )
    if note:
        print(_line(note))
    linked = {_path(tree["path"]) for _, tree in _trees(groups)}
    for item in live:
        state = "연결됨" if _path(item["path"]) in linked else "미연결"
        print(_line(f"  {state}  {item['name']}  {item['branch']}  {item['path']}"))
    if not linked:
        print("신뢰하는 작업 폴더에서 다음 명령을 실행하세요.  proofrun orca connect .")
    for group in groups:
        print(_line(f"Proofrun · {group['name']}"))
        for tree in group["trees"]:
            print(
                _line(
                    f"  {tree['id']}  {tree['name']}  {tree['agent']}  {tree['path']}"
                )
            )


def _report(run, as_json):
    results = [*run["individual"], run["combined"]]
    if as_json:
        print(json.dumps(run, ensure_ascii=False))
    else:
        print(_line(f"{run['name']} · 검증 {run['id']} · 기준 {run['base'][:12]}"))
        if run["overlaps"]:
            print("겹치는 파일  " + _line(", ".join(run["overlaps"])))
        for idx, result in enumerate(results):
            label = "통합" if idx == len(results) - 1 else result["name"]
            print(
                _line(
                    f"{label}  {result['status'].upper()}  통과 {result['passed']}  실패 {result['failed']}  건너뜀 {result['skipped']}  {result['ms']}ms"
                )
            )
            if result.get("note"):
                print("  " + _line(result["note"]))
            for failure in result.get("failures", []):
                print("  " + _line(failure))
    states = {result["status"] for result in results}
    if "error" in states:
        return 3
    if "conflict" in states:
        return 2
    return 0 if states == {"pass"} else 1


def _args(argv):
    parser = argparse.ArgumentParser(
        prog="proofrun orca",
        description="Orca 작업 폴더를 연결하고 개별 변경과 통합 결과를 검증합니다.",
        epilog="예) proofrun orca connect ../sender ../queue   •   proofrun orca check ../sender ../queue",
    )
    subs = parser.add_subparsers(dest="cmd", required=True)
    ls = subs.add_parser("list", help="Orca 작업 폴더와 Proofrun 연결 목록")
    connect = subs.add_parser(
        "connect",
        help="신뢰하는 작업 폴더 연결",
        description="이 명령으로 테스트 실행을 허용합니다. 직접 관리하거나 신뢰하는 폴더만 연결하세요.",
    )
    connect.add_argument(
        "paths", nargs="*", help="연결할 폴더 경로 (기본값은 현재 폴더)"
    )
    connect.add_argument("--agent", default="", help="담당 에이전트 이름")
    connect.add_argument("--name", default="", help="표시할 작업 이름")
    new = subs.add_parser(
        "new",
        help="신뢰하는 저장소에서 Orca 작업 생성 후 연결",
        description="Orca에 추가된 로컬 저장소의 깨끗한 기준 커밋으로 작업을 생성하고 테스트 실행을 허용합니다. 자동 설치나 프롬프트 전송은 하지 않습니다.",
    )
    new.add_argument(
        "name", help="feat/ 뒤에 붙을 작업명 (영문·숫자·하이픈·밑줄, 최대 48자)"
    )
    new.add_argument(
        "--copy-deps",
        action="store_true",
        help="기준 폴더의 npm 의존성을 새 워크트리에 독립적으로 복사",
    )
    prepare = subs.add_parser(
        "prepare", help="기존 Orca 워크트리에 원본의 npm 의존성 복사"
    )
    prepare.add_argument(
        "path", nargs="?", default=".", help="대상 워크트리 루트 (현재 폴더)"
    )
    new.add_argument("--repo", default=".", help="로컬 저장소 (현재 저장소)")
    new.add_argument("--base", default="main", help="기준 로컬 브랜치 (main)")
    new.add_argument(
        "--agent",
        choices=("none", "codex", "claude"),
        default="none",
        help="연결 후 대화형 터미널 열기 (기본값은 열지 않음)",
    )
    for cmd in (connect, new):
        cmd.add_argument(
            "--engine",
            choices=("auto", "vitest", "jest", "node", "pytest", "unittest"),
            default="auto",
        )
    check = subs.add_parser(
        "check",
        help="작업별 검사 및 임시 사본 통합 검사",
        description="기본값은 현재 저장소에 연결된 모든 작업입니다. 원본 브랜치를 병합하지 않습니다.",
        epilog="종료 코드 0 통과, 1 실패 또는 미검증, 2 충돌 또는 잘못된 인수, 3 실행 오류",
    )
    check.add_argument(
        "paths", nargs="*", help="같은 저장소의 폴더 경로 또는 작업 ID 2~6개"
    )
    disconnect = subs.add_parser("disconnect", help="연결만 해제하고 작업 폴더는 유지")
    disconnect.add_argument("path", help="폴더 경로 또는 작업 ID")
    reopen = subs.add_parser("open", help="연결된 작업에서 대화형 에이전트 터미널 열기")
    reopen.add_argument("path", nargs="?", default=".", help="작업 폴더 경로 또는 ID")
    reopen.add_argument("--agent", choices=("codex", "claude"), default="codex")
    for sub in (ls, new, prepare, connect, check, disconnect, reopen):
        sub.add_argument("--json", action="store_true", help="결과를 JSON으로 출력")
    return parser.parse_args(argv)


def main(argv=None):
    args = _args(argv)
    try:
        if args.cmd == "prepare":
            import orca_new

            result = orca_new.prepare(args.path)
            print(
                json.dumps(result, ensure_ascii=False)
                if args.json
                else _line(f"npm 의존성 복사 완료  {result['path']}")
            )
            return 0
        if args.cmd == "open":
            import orca_new

            _, tree = _match(request()["groups"], args.path)
            opened = orca_new.open_existing(tree, args.agent)
            print(
                json.dumps(opened, ensure_ascii=False)
                if args.json
                else _line(f"터미널 열림  {opened['agent']}  {opened['path']}")
            )
            return 0
        if args.cmd == "new":
            import orca_new

            tree = orca_new.create(args, request)
            if args.copy_deps:
                tree["copied"] = True
            print(
                json.dumps(tree, ensure_ascii=False)
                if args.json
                else _line(
                    f"연결됨  {tree['id']}  {tree['branch']}  {tree['path']}  {tree['agent']}"
                    + (" · npm 의존성 복사 완료" if args.copy_deps else "")
                )
            )
            return 0
        if args.cmd == "connect":
            paths = list(dict.fromkeys(_path(value) for value in args.paths or ["."]))
            for path in paths:
                if not path.is_dir():
                    raise SelectionError(f"작업 폴더를 찾지 못했습니다. {path}")
            added = []
            for path in paths:
                tree = request(
                    "/connect",
                    {
                        "folder": str(path),
                        "name": args.name,
                        "agent": args.agent,
                        "engine": args.engine,
                    },
                )
                added.append(tree)
                if not args.json:
                    print(_line(f"연결됨  {tree['id']}  {tree['name']}  {path}"))
            if args.json:
                print(json.dumps(added, ensure_ascii=False))
            return 0
        if args.cmd == "disconnect":
            # Missing worktrees are absent from groups. Their stored IDs still work.
            if re.fullmatch(r"[0-9a-f]{12}", args.path):
                key = args.path
            else:
                _, tree = _match(request()["groups"], args.path)
                key = tree["id"]
            request("/disconnect", {"tree": key})
            print(
                json.dumps({"disconnected": key})
                if args.json
                else _line(f"연결 해제  {args.path}")
            )
            return 0
        listing = request()
        groups = listing["groups"]
        if args.cmd == "list":
            _list(groups, args.json, listing.get("note", ""))
        elif args.cmd == "check":
            return _report(request("/check", _selection(groups, args.paths)), args.json)
        return 0
    except (ValueError, OSError, RuntimeError) as err:
        message = _line(err)
        print(
            json.dumps({"error": message}, ensure_ascii=False)
            if args.json
            else "오류 · " + message,
            file=sys.stderr,
        )
        return 2 if isinstance(err, SelectionError) else 3


if __name__ == "__main__":
    sys.exit(main())
