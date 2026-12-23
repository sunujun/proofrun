"""Opt-in local Orca provisioning. Never prompt an agent or remove any files."""

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from orca_bridge import discover
from orca_deps import check_source, copy_deps

_BUNDLED = Path(
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
)
_TITLES = {"codex": "Codex", "claude": "Claude Code", "none": ""}


def _run(*cmd):
    try:
        return subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            env={
                k: v
                for k, v in os.environ.items()
                if k in ("HOME", "PATH", "USER", "TMPDIR", "LANG", "LOGNAME")
            },
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            f"{Path(cmd[0]).name} {cmd[1]} 실행을 완료하지 못했습니다."
        ) from exc


def _orca(*args):
    binary = (
        shutil.which("orca") or "/Applications/Orca.app/Contents/Resources/bin/orca"
    )
    if not os.path.isabs(binary):
        raise ValueError("설치된 Orca CLI의 경로를 확인하세요.")
    data = json.loads(_run(binary, *args, "--environment", "local", "--json"))
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise ValueError(f"Orca {args[0]} 실행에 실패했습니다.")


def _git(root, *args):
    return os.fsdecode(
        _run("git", "-C", str(root), "-c", "core.fsmonitor=false", *args)
    ).rstrip("\n")


def _locate(root, branch):
    # Match the exact local ref in the source repo, never a display name or a
    # path supplied by another Orca project. -z also preserves spaces and UTF-8.
    entries = _git(root, "worktree", "list", "--porcelain", "-z").split("\0\0")
    for entry in entries:
        rows = entry.split("\0")
        if "branch refs/heads/" + branch in rows and rows[0].startswith("worktree "):
            return Path(rows[0][9:]).resolve()
    return None


def _command(agent):
    if agent == "codex":
        return str(_BUNDLED) if os.access(_BUNDLED, os.X_OK) else "codex"
    if agent == "claude":
        return "claude"
    raise ValueError("지원하지 않는 에이전트입니다.")


def start_session(folder, agent):
    _orca(
        "terminal",
        "create",
        "--worktree",
        "path:" + str(folder),
        "--command",
        _command(agent),
        "--title",
        _TITLES[agent],
    )


def open_existing(tree, agent):
    path = Path(tree["path"]).expanduser().resolve(strict=True)
    ready, trees = discover()
    if not ready or not any(Path(t["path"]).resolve() == path for t in trees):
        raise ValueError("Orca에서 활성 상태인 로컬 워크트리를 선택하세요.")
    start_session(path, agent)
    return {"path": str(path), "agent": _TITLES[agent]}


def _prepare(root, folder, files):
    try:
        _git(folder, "check-ignore", "node_modules/")
    except ValueError as exc:
        raise ValueError("Git이 node_modules/를 무시하는지 확인하세요.") from exc
    copy_deps(root, folder, files)


def prepare(path):
    folder = Path(path).expanduser().resolve(strict=True)
    # Git lists the main worktree first, regardless of the active branch name.
    rows = _git(folder, "worktree", "list", "--porcelain", "-z").split("\0\0")
    roots = [
        Path(row.split("\0", 1)[0][9:]).resolve()
        for row in rows
        if row.startswith("worktree ")
    ]
    if len(roots) < 2 or folder not in roots[1:]:
        raise ValueError("복사할 대상은 별도의 Git 워크트리 루트여야 합니다.")
    root = roots[0]
    ready, trees = discover()
    active = {Path(t["path"]).resolve() for t in trees}
    if not ready or not {root, folder} <= active:
        raise ValueError("Orca에서 원본과 대상 작업 폴더가 활성 상태인지 확인하세요.")
    _prepare(root, folder, check_source(root))
    return {"path": str(folder), "source": str(root), "copied": True}


def create(args, request):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", args.name):
        raise ValueError(
            "작업 이름은 영문이나 숫자로 시작하고 영문, 숫자, -, _ 만 48자 이내로 사용하세요."
        )
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./-]{0,119}", args.base):
        raise ValueError("기준 브랜치 이름을 확인하세요.")
    root = Path(
        _git(Path(args.repo).expanduser().resolve(), "rev-parse", "--show-toplevel")
    ).resolve()
    branch = "feat/" + args.name
    ready, trees = discover()
    if not ready or not any(Path(t["path"]).resolve() == root for t in trees):
        raise ValueError(
            "Orca에서 로컬 저장소를 먼저 추가한 후 해당 경로로 실행하세요."
        )
    _git(root, "check-ref-format", "refs/heads/" + args.base)
    sha = _git(root, "rev-parse", "--verify", f"refs/heads/{args.base}^{{commit}}")
    if _git(root, "rev-parse", "HEAD") != sha or _git(
        root, "status", "--porcelain", "-z"
    ):
        raise ValueError("변경 사항이 없는 기준 커밋의 폴더를 --repo로 지정하세요.")
    if _git(root, "branch", "--list", branch):
        raise ValueError(f"{branch} 브랜치가 이미 있습니다. 다른 이름을 사용하세요.")
    files = check_source(root) if args.copy_deps else None
    try:
        _orca(
            "worktree",
            "create",
            "--repo",
            "path:" + str(root),
            "--name",
            args.name,
            "--branch",
            branch,
            "--base-branch",
            args.base,
            "--setup",
            "skip",
        )
    except ValueError as exc:
        found = _locate(root, branch)
        where = str(found) if found else branch
        raise ValueError(
            f"{exc} Orca에서 {where} 생성 여부를 확인한 뒤 해당 폴더에서 proofrun orca connect . 을 실행하세요."
        ) from exc
    folder = _locate(root, branch)
    if not folder:
        raise ValueError(
            f"생성된 {branch} 경로를 확인하지 못했습니다. proofrun orca list 로 확인 후 작업 폴더에서 proofrun orca connect . 을 실행하세요."
        )
    try:
        if (
            _git(folder, "rev-parse", "HEAD") != sha
            or _git(folder, "symbolic-ref", "--short", "HEAD") != branch
            or _git(folder, "status", "--porcelain", "-z")
        ):
            raise ValueError("새 작업의 브랜치나 상태가 예상과 다릅니다.")
        if files:
            _prepare(root, folder, files)
        tree = request(
            "/connect",
            {
                "folder": str(folder),
                "agent": _TITLES[args.agent],
                "name": args.name,
                "engine": args.engine,
            },
        )
    except (OSError, ValueError) as exc:
        cmd = shlex.join(
            ["proofrun", "orca", "connect", str(folder), "--engine", args.engine]
        )
        raise ValueError(
            f"{exc} 생성한 폴더는 유지했습니다. {folder} 에서 상태와 테스트 의존성을 확인하고 다시 연결하세요.  {cmd}"
        ) from exc
    if args.agent != "none":
        command = _command(args.agent)
        try:
            start_session(folder, args.agent)
        except ValueError as exc:
            raise ValueError(
                f"작업 생성과 연결은 완료됐지만 터미널을 확인하지 못했습니다. Orca에서 {folder} 를 열고 세션이 없다면 {command} 를 실행하세요."
            ) from exc
    return {**tree, "path": str(folder), "branch": branch, "agent": _TITLES[args.agent]}
