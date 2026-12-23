"""Offline tests of Orca selection, transport, presentation, and exit codes."""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import orca_cli as cli


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))

    def tree(key):
        root = tmp_path / ("tree " + key)
        root.mkdir()
        return {
            "id": key,
            "name": "작업 " + key,
            "path": str(root),
            "agent": "Codex",
            "branch": "feat/example",
        }

    groups = [
        {"id": "first", "name": "첫 번째", "trees": [tree("x"), tree("y")]},
        {"id": "other", "name": "나머지", "trees": [tree("z")]},
    ]
    result = {
        "name": "진단",
        "status": "pass",
        "passed": 3,
        "failed": 0,
        "skipped": 0,
        "ms": 5,
    }
    run = {
        "id": "run1",
        "name": "대상",
        "base": "ff9911",
        "overlaps": [],
        "individual": [result, result],
        "combined": result.copy(),
    }
    calls = []

    def request(suffix="", body=None):
        calls.append((suffix, body))
        return {
            "": {"groups": groups},
            "/connect": groups[0]["trees"][0],
            "/disconnect": {},
            "/check": run,
        }[suffix]

    monkeypatch.setattr(cli, "request", request)
    return SimpleNamespace(calls=calls, groups=groups, run=run)


def test_local_transport(monkeypatch):
    connection = Mock()
    factory = Mock(return_value=connection)
    monkeypatch.setattr(cli, "HTTPConnection", factory)
    monkeypatch.setattr(cli.cli, "URL", cli.cli.local_url("4922"))
    response = io.BytesIO(b'{"id":"run1"}')
    response.status = 200
    connection.getresponse.return_value = response
    payload = {"trees": ["x", "y"], "repo": "first"}
    assert cli.request("/check", payload) == {"id": "run1"}
    factory.assert_called_once_with("127.0.0.1", 4922, timeout=600)
    method, url, body, headers = connection.request.call_args.args
    assert (method, url) == ("POST", "/api/orca/check")
    assert headers["X-Proofrun"] == "local"
    assert json.loads(body) == payload
    connection.close.assert_called_once()


def test_transport_no_redirects(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(cli, "HTTPConnection", Mock(return_value=connection))
    response = io.BytesIO(b"{}")
    response.status = 307
    connection.getresponse.return_value = response
    with pytest.raises(ValueError, match="307"):
        cli.request("/connect", {"folder": "private"})
    connection.request.assert_called_once()
    connection.close.assert_called_once()


def test_connect_defaults_to_caller_and_resolves_each_path(fake, monkeypatch):
    monkeypatch.chdir("tree x")
    assert cli.main(["connect"]) == 0
    assert fake.calls == [
        (
            "/connect",
            {"folder": str(Path.cwd()), "name": "", "engine": "auto", "agent": ""},
        )
    ]
    assert (
        cli.main(
            [
                "connect",
                "~/tree y",
                ".",
                "../tree x",
                "--engine",
                "pytest",
                "--agent",
                "테스트",
                "--name",
                "설정",
            ]
        )
        == 0
    )
    assert fake.calls[1:] == [
        (
            "/connect",
            {
                "folder": tree["path"],
                "engine": "pytest",
                "agent": "테스트",
                "name": "설정",
            },
        )
        for tree in reversed(fake.groups[0]["trees"])
    ]


def test_inexistent_path_does_not_partially_connect(fake):
    assert cli.main(["connect", "tree x", "not present"]) != 0
    assert fake.calls == []


def test_live_list_and_unlink_are_readable_without_changing_git(
    fake, monkeypatch, capsys
):
    live = [
        *fake.groups[0]["trees"],
        {"path": "/unlinked", "name": "미연결", "branch": "main"},
    ]
    monkeypatch.setitem(
        sys.modules, "orca_bridge", SimpleNamespace(discover=lambda: (True, live))
    )
    assert cli.main(["list", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["worktrees"] == live and status["groups"] == fake.groups
    assert cli.main(["list"]) == 0
    summary = capsys.readouterr().out
    assert "/unlinked" in summary and "tree z" in summary
    assert cli.main(["disconnect", "tree x"]) == 0
    assert fake.calls[-1] == ("/disconnect", {"tree": "x"})
    assert Path("tree x").is_dir()


@pytest.mark.parametrize(
    "values", [["x"], ["tree x", "x"], ["x", "z"], ["y", "unknown"], ["x"] * 7]
)
def test_invalid_selection_does_not_start_a_run(fake, values):
    assert cli.main(["check", *values]) == 2
    assert fake.calls == [("", None)]


def test_check_from_nested_directory_and_main_worktree(fake, monkeypatch):
    Path("tree y/nested").mkdir()
    monkeypatch.chdir("tree y/nested")
    assert cli.main(["check"]) == 0
    payload = ("/check", {"repo": "first", "trees": ["x", "y"]})
    assert fake.calls[-1] == payload
    monkeypatch.chdir("../..")
    monkeypatch.setattr(
        cli, "_git_folder", lambda root: "other" if root.name == "tree z" else "common"
    )
    assert cli.main(["check"]) == 0
    assert fake.calls[-1] == payload


@pytest.mark.parametrize(
    "status,code",
    [("pass", 0), ("fail", 1), ("conflict", 2), ("error", 3), ("skipped", 1)],
)
def test_check_json_and_exit_codes(fake, status, code, capsys):
    fake.run["combined"]["status"] = status
    assert cli.main(["check", "tree y", "x", "--json"]) == code
    assert fake.calls[-1] == ("/check", {"repo": "first", "trees": ["y", "x"]})
    assert json.loads(capsys.readouterr().out) == fake.run


def test_individual_failure_blocks_even_if_combination_passes(fake, capsys):
    fake.run["individual"][0].update(
        status="fail", failed=1, failures=["잘못된 ID\x1b[2J"]
    )
    assert cli.main(["check", "x", "y"]) == 1
    summary = capsys.readouterr().out
    assert "잘못된 ID" in summary and "\x1b" not in summary and "통합  PASS" in summary


def test_disconnect_stale_id_without_resolving_folder(fake):
    assert cli.main(["disconnect", "0123abcdef45"]) == 0
    assert fake.calls == [("/disconnect", {"tree": "0123abcdef45"})]


@pytest.fixture
def provision(fake, monkeypatch):
    import orca_new as new

    root = Path.cwd()
    folder = root / "새 폴더"
    folder.mkdir()
    state = SimpleNamespace(
        root=root,
        folder=folder,
        calls=[],
        dirty="",
        existing="",
        branch="feat/sender",
        fail="",
        linked=True,
    )

    def fake_git(cwd, *args):
        if args[0] == "worktree":
            return f"worktree {root}\0HEAD abc\0branch refs/heads/main\0\0worktree {folder}\0HEAD abc\0branch refs/heads/feat/sender\0\0"
        if args[0] == "rev-parse":
            return str(root) if args[1] == "--show-toplevel" else "abc"
        if args[0] == "status":
            return state.dirty
        if args[0] == "symbolic-ref":
            return state.branch
        if args[0] == "branch":
            return state.existing
        assert args[0] == "check-ref-format"
        return ""

    def fake_orca(*args):
        state.calls.append(args)
        if args[0] == state.fail:
            raise ValueError("Orca unavailable")

    monkeypatch.setattr(new, "_git", fake_git)
    monkeypatch.setattr(new, "_orca", fake_orca)
    monkeypatch.setattr(new, "discover", lambda: (state.linked, [{"path": str(root)}]))
    return state


def test_create_only_when_clean_and_registered(fake, provision, capsys):
    provision.linked = False
    assert cli.main(["new", "sender"]) != 0
    provision.linked = True
    provision.dirty = " M changes"
    assert cli.main(["new", "sender"]) != 0
    provision.dirty = ""
    provision.existing = "feat/sender"
    assert cli.main(["new", "sender"]) != 0
    assert not provision.calls and not fake.calls
    provision.existing = ""
    assert cli.main(["new", "sender", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["branch"] == "feat/sender"
    assert provision.calls == [
        (
            "worktree",
            "create",
            "--repo",
            "path:" + str(provision.root),
            "--name",
            "sender",
            "--branch",
            "feat/sender",
            "--base-branch",
            "main",
            "--setup",
            "skip",
        )
    ]
    assert fake.calls == [
        (
            "/connect",
            {
                "folder": str(provision.folder),
                "agent": "",
                "engine": "auto",
                "name": "sender",
            },
        )
    ]


def test_orca_command_is_local_and_json(monkeypatch):
    import orca_new as new

    proc = Mock(return_value=b'{"ok":true}')
    monkeypatch.setattr(new, "_run", proc)
    monkeypatch.setattr(new.shutil, "which", lambda name: "/usr/local/bin/orca")
    new._orca("worktree", "create")
    proc.assert_called_once_with(
        "/usr/local/bin/orca", "worktree", "create", "--environment", "local", "--json"
    )
    proc.return_value = b'{"ok":false}'
    with pytest.raises(ValueError):
        new._orca("worktree", "create")


@pytest.mark.parametrize(
    "args",
    [
        ["../x"],
        ["a;ls"],
        ["foo bar"],
        ["n" * 49],
        ["sender", "--base=--bad;command"],
    ],
)
def test_invalid_name_or_base_has_no_side_effect(fake, provision, args):
    assert cli.main(["new", *args]) != 0
    assert not provision.calls and not fake.calls


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_agent_opens_an_interactive_terminal_with_no_prompt(fake, provision, agent):
    assert cli.main(["new", "sender", "--agent", agent, "--engine", "pytest"]) == 0
    assert fake.calls[0][1]["engine"] == "pytest"
    terminal = provision.calls[1]
    assert terminal[:5] == (
        "terminal",
        "create",
        "--worktree",
        "path:" + str(provision.folder),
        "--command",
    )
    assert len(terminal) == 8 and Path(terminal[5]).name == agent
    assert terminal[6] == "--title"


@pytest.mark.parametrize("failure", ["worktree", "changed", "connect", "terminal"])
def test_partial_creation_reports_saved_path(
    fake, provision, monkeypatch, capsys, failure
):
    if failure == "changed":
        provision.branch = "wrong"
    if failure == "connect":
        monkeypatch.setattr(
            cli, "request", Mock(side_effect=ValueError("install dependencies"))
        )
    provision.fail = failure
    assert cli.main(["new", "sender", "--agent", "claude"]) != 0
    assert str(provision.folder) in capsys.readouterr().err
    assert provision.folder.is_dir()
    assert len(provision.calls) == (2 if failure == "terminal" else 1)
    if failure in ("worktree", "changed"):
        assert not fake.calls


def test_open_requires_both_proofrun_and_local_orca(fake, monkeypatch):
    import orca_new

    command = Mock()
    monkeypatch.setattr(orca_new, "_orca", command)
    monkeypatch.setattr(orca_new, "discover", lambda: (True, []))
    assert cli.main(["open", "x"]) != 0
    assert not command.called
    monkeypatch.setattr(
        orca_new, "discover", lambda: (True, [fake.groups[0]["trees"][0]])
    )
    assert cli.main(["open", "x"]) == 0
    args = command.call_args.args
    assert args[:2] == ("terminal", "create") and "--prompt" not in args
    assert args[args.index("--command") + 1].endswith("codex")
