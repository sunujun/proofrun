"""CLI contract tests using an in-memory transport. Never contact the local API."""

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import cli
import handoff


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "other project"
    root.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(root)
    calls = []
    report = {
        "id": 21,
        "engine": "vitest",
        "verdict": "block",
        "ref": "worktree",
        "durationMs": 23,
        "repeat": 3,
        "unstable": 1,
        "tests": [
            {
                "file": "src/test.ts",
                "name": "알림 처리",
                "status": "failed",
                "message": "raw-sensitive",
                "unstable": True,
            }
        ],
        "counts": {"total": 1, "passed": 0, "skipped": 0, "failed": 1},
    }
    routes = {
        "": {
            "projects": [
                {
                    "key": "foo",
                    "label": "Example",
                    "engine": "vitest",
                    "path": "~/other project",
                },
                {"key": "bar", "label": ".", "engine": "node", "path": "~/unrelated"},
            ]
        },
        "/foo": {"history": [{"id": 21}]},
        "/foo/run": {"job": "j1"},
        "/jobs/j1": {"run": 21},
        "/foo/runs/21": report,
        "/foo/runs/12": {**report, "id": 12},
        "/foo/baseline": {"baseline": None},
    }

    def fake_urlopen(req, timeout):
        assert timeout > 0 and req.full_url.startswith(cli.URL)
        assert req.get_header("X-proofrun") == "local"
        suffix = req.full_url.removeprefix(cli.URL)
        body = json.loads(req.data) if req.data else None
        calls.append((req.get_method(), suffix, body))
        result = (
            {"watching": ["foo"] if body["enabled"] else []}
            if suffix == "/foo/watch"
            else routes[suffix]
        )
        return io.BytesIO(json.dumps(result).encode())

    monkeypatch.setattr(cli.LOCAL, "open", fake_urlopen)
    return calls, routes


def test_custom_port_stays_local():
    assert cli.local_url("4678") == "http://127.0.0.1:4678/api/projects"
    for value in ("-1", "0", "09", "65536", "8080/path", "12:80", "foo"):
        with pytest.raises(SystemExit, match="PROOFRUN_PORT"):
            cli.local_url(value)


@pytest.mark.parametrize(
    ("args", "ref", "repeat"),
    [
        (["."], "worktree", 1),
        (["--head", "--repeat", "5"], "HEAD", 5),
        (["../other project", "--repeat", "3"], "worktree", 3),
        (["Example", "--repeat", "2"], "worktree", 2),
    ],
)
def test_run_caller_directory(project, args, ref, repeat, capsys):
    calls, routes = project
    assert cli.main(["run", *args, "--json"]) == 1
    assert calls == [
        ("GET", "", None),
        ("POST", "/foo/run", {"ref": ref, "repeat": repeat}),
        ("GET", "/jobs/j1", None),
        ("GET", "/foo/runs/21", None),
    ]
    assert json.loads(capsys.readouterr().out) == routes["/foo/runs/21"]


@pytest.mark.parametrize(
    ("verdict", "status"), [("pass", 0), ("review", 2), ("error", 3)]
)
def test_run_exitcode(project, verdict, status, capsys):
    _, routes = project
    routes["/foo/runs/21"]["verdict"] = verdict
    assert cli.main(["run", ".", "--repeat", "3"]) == status
    output = capsys.readouterr().out
    assert verdict.upper() in output
    if verdict != "error":
        assert "반복 3회" in output and "결과가 달라진 검사 1건" in output


@pytest.mark.parametrize(
    "args",
    [
        ["run", "--repeat", "0"],
        ["run", "--repeat", "6"],
        ["run", "--repeat", "1.5"],
        ["watch", ".", "enable"],
        ["draft", "--kind", "publish"],
        ["draft", "--id", "0"],
    ],
)
def test_parser_rejects_before_network(project, args):
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2 and project[0] == []


@pytest.mark.parametrize(
    ("args", "enabled"),
    [
        ([".", "on"], True),
        (["foo", "off"], False),
        (["on"], True),
    ],
)
def test_watch(project, args, enabled, capsys):
    calls, _ = project
    assert cli.main(["watch", *args]) == 0
    assert calls == [("GET", "", None), ("POST", "/foo/watch", {"enabled": enabled})]
    assert ("켜짐" if enabled else "꺼짐") in capsys.readouterr().out


def test_draft_local_and_read_only(project, capsys):
    calls, routes = project
    assert cli.main(["draft", "."]) == 0
    text = capsys.readouterr().out
    assert text == handoff.render(routes["/foo/runs/21"])
    assert "알림 처리" not in text and "raw-sensitive" not in text
    assert calls == [
        ("GET", "", None),
        ("GET", "/foo", None),
        ("GET", "/foo/runs/21", None),
    ]
    calls.clear()
    assert (
        cli.main(["draft", "foo", "--kind", "agent", "--include-names", "--id", "12"])
        == 0
    )
    text = capsys.readouterr().out
    assert text == handoff.render(routes["/foo/runs/12"], "agent", True)
    assert "알림 처리" in text and "raw-sensitive" not in text
    assert calls == [("GET", "", None), ("GET", "/foo/runs/12", None)]


def test_draft_no_history_and_bad_report(project):
    _, routes = project
    routes["/foo"]["history"] = []
    with pytest.raises(SystemExit, match="실행 기록"):
        cli.main(["draft"])
    routes["/foo/runs/12"] = {}
    with pytest.raises(SystemExit, match="Proofrun"):
        cli.main(["draft", "--id", "12"])


def test_show_and_baseline(project, capsys):
    calls, routes = project
    assert cli.main(["show", ".", "--id", "12", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == routes["/foo/runs/12"]
    assert cli.main(["baseline", ".", "--id", "0"]) == 0
    assert calls[-1] == ("POST", "/foo/baseline", {"number": None})


def test_launcher_preserves_working_directory_without_server(tmp_path):
    # Run the real shell entry point against a harmless probe in a disposable sibling.
    tools = tmp_path / "tools with spaces"
    sibling = tmp_path / "source"
    sibling.mkdir()
    python = tools / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    launcher = tools / "proofrun"
    shutil.copy2(Path(cli.__file__).with_name("proofrun"), launcher)
    (tools / "cli.py").write_text(
        "from pathlib import Path\nimport sys\nprint(Path.cwd())\nprint(*sys.argv[1:])\n"
    )
    process = subprocess.run(
        [launcher, "run", ".", "--repeat", "3"],
        cwd=sibling,
        check=True,
        text=True,
        capture_output=True,
    )
    assert process.stdout.splitlines() == [str(sibling.resolve()), "run . --repeat 3"]
