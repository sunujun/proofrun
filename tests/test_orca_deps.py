"""Exercise npm preparation in disposable folders without launching Orca."""

import json
from unittest.mock import Mock

import pytest

import orca_cli as cli
import orca_deps
import orca_new as new


@pytest.fixture
def pair(tmp_path, monkeypatch):
    main = tmp_path.resolve() / "원본"
    target = tmp_path.resolve() / "새 작업"
    package = {"dependencies": {"vitest": "4"}}
    entries = {"node_modules/vitest": {"version": "4"}}
    lock = {"packages": {"": package, **entries}}
    for folder in (main, target):
        folder.mkdir()
        (folder / "package.json").write_text(json.dumps(package))
        (folder / "package-lock.json").write_text(json.dumps(lock))
    modules = main / "node_modules"
    modules.mkdir()
    (modules / ".package-lock.json").write_text(json.dumps({"packages": entries}))
    (modules / "vitest").mkdir()
    (modules / "vitest/package.json").write_text('{"version":"4"}')
    (modules / ".bin").mkdir()
    (modules / ".bin/vitest").symlink_to("../vitest/runner")
    (modules / "vitest/runner").write_text("test")
    (modules / ".vite").mkdir()
    (main / ".env").write_text("not copied")

    def git(folder, *args):
        if args[0] == "worktree":
            return f"worktree {main}\0branch refs/heads/main\0\0worktree {target}\0branch refs/heads/feat/task\0\0"
        if args[0] == "rev-parse":
            return str(main) if args[1] == "--show-toplevel" else "abc"
        if args[0] == "symbolic-ref":
            return "feat/task"
        assert args[0] in ("status", "branch", "check-ref-format", "check-ignore")
        return ""

    monkeypatch.setattr(new, "_git", git)
    monkeypatch.setattr(
        new, "discover", lambda: (True, [{"path": str(main)}, {"path": str(target)}])
    )
    monkeypatch.setattr(new, "_orca", Mock())
    monkeypatch.setattr(cli, "request", Mock(return_value={"id": "test"}))
    monkeypatch.chdir(target)
    return main, target


@pytest.mark.parametrize("fallback", [False, True])
def test_prepare_isolated_and_repeat_safe(pair, monkeypatch, capsys, fallback):
    main, target = pair
    if fallback:
        monkeypatch.setattr(orca_deps.subprocess, "run", Mock(side_effect=OSError))
    assert cli.main(["prepare", ".", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["source"] == str(main)
    assert not (target / ".env").exists()
    assert not (target / "node_modules/.vite").exists()
    runner = target / "node_modules/.bin/vitest"
    assert runner.is_symlink() and runner.read_text() == "test"
    runner.write_text("new")
    assert cli.main(["prepare"]) == 3
    assert runner.read_text() == "new"
    assert (main / "node_modules/.bin/vitest").read_text() == "test"
    assert not cli.request.called and not new._orca.called


def test_new_copies_only_when_requested_and_before_connect(pair, capsys):
    main, target = pair
    args = ["new", "task", "--repo", str(main)]
    assert cli.main(args) == 0
    assert not (target / "node_modules").exists()

    def connect(*args):
        assert (target / "node_modules/.bin/vitest").is_file()
        return {"id": "ready"}

    cli.request.side_effect = connect
    assert cli.main([*args, "--copy-deps"]) == 0
    assert "npm 의존성 복사 완료" in capsys.readouterr().out


def test_new_preflight_before_branch_creation(pair):
    main, _target = pair
    (main / "node_modules/.package-lock.json").unlink()
    assert cli.main(["new", "task", "--repo", str(main), "--copy-deps"]) == 3
    assert not new._orca.called and not cli.request.called


@pytest.mark.parametrize(
    "case",
    [
        "package.json",
        "package-lock.json",
        "missing",
        "root-link",
        "outside",
        "foreign",
        "unregistered",
        "stale",
        "config",
        "dest-link",
    ],
)
def test_prepare_refuses_unsafe_copies(pair, monkeypatch, case):
    main, target = pair
    modules = main / "node_modules"
    if case.startswith("package"):
        (target / case).write_text("{}")
    elif case == "missing":
        (modules / "vitest/package.json").unlink()
    elif case == "root-link":
        modules.rename(main / "other")
        modules.symlink_to("other")
    elif case == "outside":
        (modules / "vitest/link").symlink_to("../../.env")
    elif case == "foreign":
        monkeypatch.setattr(new, "_git", lambda *args: f"worktree {main}\0\0")
    elif case == "unregistered":
        monkeypatch.setattr(new, "discover", lambda: (False, []))
    elif case == "stale":
        path = modules / ".package-lock.json"
        path.write_text(path.read_text().replace('"4"', '"5"'))
    elif case == "config":
        (modules / "vitest/.npmrc").touch()
    elif case == "dest-link":
        (target / "node_modules").symlink_to("missing")
    assert cli.main(["prepare", str(target)]) == 3
    assert not (target / "node_modules").exists()
    assert (target / "node_modules").is_symlink() == (case == "dest-link")
    assert not list(target.glob(".proofrun-deps-*"))


def test_racing_install_never_overwrites(pair, monkeypatch):
    _main, target = pair
    copy = orca_deps._copy

    def concurrent(source, stage):
        copy(source, stage)
        (target / "node_modules").mkdir()
        (target / "node_modules/new").touch()

    monkeypatch.setattr(orca_deps, "_copy", concurrent)
    assert cli.main(["prepare"]) == 3
    assert (target / "node_modules/new").exists()
    assert not list(target.glob(".proofrun-deps-*"))
