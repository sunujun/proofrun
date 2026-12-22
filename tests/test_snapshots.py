import os
import subprocess

import pytest

import snapshots as src
from snapshots import SnapshotError, describe, fingerprint, snapshot


def git(repo, *args):
    return subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgSign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        cwd=repo,
    ).stdout


def save(file, text="data"):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf8")


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "workspace"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    save(path / "app" / "core.js", "old")
    save(path / "app" / "old.js", "bye")
    save(path / "app" / "renamed.js", "move")
    save(path / "app" / "runner", "#!/bin/sh\n")
    (path / "app" / "runner").chmod(0o700)
    save(path / ".gitignore", "ignored/\nnode_modules/\n")
    save(path / "dist" / "index.js", "tracked bundle")
    save(path / "config" / "service-account.json", "key")
    save(path / ".env.test", "token")
    save(path / ".npmrc", "private")
    save(path / ".gitattributes", "app/old.js export-ignore\n")
    git(path, "add", "--all")
    git(path, "commit", "-qm", "first")
    return path


def test_working_changes_and_immutable_head(repo):
    save(repo / "app" / "core.js", "staged")
    git(repo, "add", "app/core.js")
    save(repo / "app" / "core.js", "dirty-with-staged")
    (repo / "app" / "old.js").unlink()
    git(repo, "mv", "app/renamed.js", "app/new name.js")
    save(repo / "app" / "unstaged.ts")
    save(repo / "app" / "added -1.ts")
    git(repo, "add", "app/added -1.ts")
    save(repo / ".env.test", "other")
    save(repo / "config" / "service-account.json", "private")
    save(repo / "ignored" / "x.txt")
    save(repo / "dist" / "index.js", "regenerated")
    initial_index = (repo / ".git" / "index").stat().st_mtime_ns
    meta = describe(repo)
    assert meta["git"] and meta["branch"] == "main"
    assert meta["head"] == git(repo, "rev-parse", "HEAD").decode().strip()
    assert {r["path"]: r["status"] for r in meta["changes"]} == {
        "app/core.js": "modified",
        "app/old.js": "deleted",
        "app/new name.js": "renamed",
        "app/unstaged.ts": "untracked",
        "app/added -1.ts": "added",
    }
    with snapshot(repo) as current, snapshot(repo, "HEAD") as base:
        assert (base / "app" / "old.js").read_text() == "bye"
        assert (base / "app" / "core.js").read_text() == "old"
        assert (base / "app" / "renamed.js").exists()
        assert (current / "app" / "core.js").read_text() == "dirty-with-staged"
        assert (current / "app" / "new name.js").read_text() == "move"
        assert (current / "app" / "unstaged.ts").exists()
        assert (current / "app" / "added -1.ts").exists()
        assert not (current / "app" / "old.js").exists()
        for d in (current, base):
            assert os.access(d / "app" / "runner", os.X_OK)
            assert not any(
                (d / k).exists()
                for k in (".git", ".env.test", "ignored", "dist", "config", ".npmrc")
            )
        save(current / "app" / "core.js", "a temporary change")
    assert not current.exists() and not base.exists()
    assert (repo / "app" / "core.js").read_text() == "dirty-with-staged"
    assert (repo / ".git" / "index").stat().st_mtime_ns == initial_index


def test_non_git_ignores_fingerprints_and_cleanup(tmp_path):
    save(tmp_path / "index.py", "a")
    assert describe(tmp_path) == {
        "git": False,
        "branch": None,
        "head": None,
        "changes": [],
    }
    stamp = fingerprint(tmp_path)
    save(tmp_path / ".pg" / "dsn")
    save(tmp_path / ".venv" / "p")
    save(tmp_path / "cache" / "secret.yaml")
    save(tmp_path / "coverage" / "report")
    assert stamp == fingerprint(tmp_path)
    save(tmp_path / ".gitignore", "ignored/\n")
    save(tmp_path / "ignored" / "file")
    with pytest.raises(ValueError, match="consumer error"), snapshot(tmp_path) as root:
        assert {item.name for item in root.iterdir()} == {"index.py", ".gitignore"}
        raise ValueError("consumer error")
    assert not root.exists()
    assert not (tmp_path / ".git").exists()
    with pytest.raises(SnapshotError), snapshot(tmp_path, "HEAD"):
        pass


def test_fingerprint_skips_build_outputs_but_includes_edits(repo):
    stamp = fingerprint(repo)
    for path in [
        "dist/index.js",
        "build/out",
        "node_modules/pkg/a.js",
        "ignored/new.ts",
        "tmp/x.log",
        ".env.test",
        "app/.tmp/a.txt",
        "artifacts/results.json",
    ]:
        save(repo / path, "new")
        assert fingerprint(repo) == stamp
    save(repo / "newfile.js")
    changed = fingerprint(repo)
    assert changed != stamp
    save(repo / "newfile.js", "new contents")
    assert changed != fingerprint(repo)
    (repo / "newfile.js").unlink()
    assert stamp == fingerprint(repo)
    (repo / "app" / "core.js").unlink()
    assert stamp != fingerprint(repo)


def test_project_subfolder_is_scoped(repo):
    save(repo / "other.txt")
    save(repo / "app" / "new.txt")
    folder = repo / "app"
    assert describe(folder)["changes"] == [{"path": "new.txt", "status": "untracked"}]
    with snapshot(folder) as current, snapshot(folder, "HEAD") as base:
        assert (base / "core.js").exists()
        assert (current / "new.txt").exists()
        assert not (base / "new.txt").exists()
        assert not (current / "other.txt").exists()


def test_prepare_digest_matches_copied_generation(repo):
    save(repo / "app" / "added.js")
    expected = fingerprint(repo)
    with src.prepare(repo) as (folder, digest):
        assert digest == expected == fingerprint(repo)
        save(repo / "app" / "added.js", "changed after copy")
        assert digest != fingerprint(repo)
        assert (folder / "app" / "added.js").read_text() == "data"
    assert not folder.exists()
    with src.prepare(repo, "HEAD") as (folder, digest):
        assert digest is None
        assert not (folder / "app" / "added.js").exists()
    assert not folder.exists()


@pytest.mark.parametrize("git_project", [True, False])
def test_explicit_test_code_preserved_without_exposing_credentials(
    tmp_path, git_project
):
    if git_project:
        git(tmp_path, "init", "-q")
    safe = {
        "tests/test_credentials.py",
        "tests/secret_test.py",
        "tests/secret.test.ts",
        "tests/api-key.spec.tsx",
        "test/test-access-token.mjs",
    }
    excluded = {
        "tests/test_credentials.json",
        "tests/credentials.test.yaml",
        "tests/secrets.spec.pem",
        "tests/test_private_key.p8",
        "tests/.env.test.js",
        "tests/credentials.py",
        "tests/secret.ts",
        "tests/credentials/test_data.py",
        "tests/secrets.test.js/hidden.txt",
    }
    for name in safe | excluded:
        save(tmp_path / name)
    if git_project:
        assert {item["path"] for item in describe(tmp_path)["changes"]} == safe
        git(tmp_path, "add", "--all")
        git(tmp_path, "commit", "-qm", "files")
    for ref in ["worktree", "HEAD"] if git_project else ["worktree"]:
        with snapshot(tmp_path, ref) as folder:
            assert {
                item.relative_to(folder).as_posix()
                for item in folder.rglob("*")
                if item.is_file()
            } == safe
    stamp = fingerprint(tmp_path)
    save(tmp_path / "tests/test_credentials.json", "ignored")
    assert fingerprint(tmp_path) == stamp
    save(tmp_path / "tests/test_credentials.py", "modified test")
    assert fingerprint(tmp_path) != stamp


def test_symlink_ancestor_and_submodule_not_read(repo):
    outside = repo.parent / "outside"
    save(outside / "core.js", "private")
    (repo / "app").rename(repo / "previous")
    (repo / "app").symlink_to(outside, target_is_directory=True)
    (repo / "link.js").symlink_to(outside / "core.js")
    git(repo, "add", "--", "link.js")
    git(repo, "commit", "-qm", "link")
    with snapshot(repo) as working, snapshot(repo, "HEAD") as base:
        assert (base / "app" / "core.js").read_text() == "old"
        assert not (working / "app").exists()
        assert not (working / "link.js").is_symlink()
        assert not (base / "link.js").exists()
    alias = repo.parent / "alias"
    alias.symlink_to(repo, target_is_directory=True)
    with pytest.raises(SnapshotError), snapshot(alias):
        pass


def test_dependencies_available_without_linking_hidden_or_external_paths(repo):
    deps = repo / "node_modules"
    save(deps / "vitest" / "index.js")
    save(deps / ".vite" / "cache")
    nested = deps / ".pnpm" / "thing@1" / "node_modules" / "thing"
    save(nested / "index.js")
    (deps / "thing").symlink_to(nested)
    (deps / "linked-outside").symlink_to(repo / "app")
    with snapshot(repo) as dest:
        modules = dest / "node_modules"
        assert (modules / "vitest" / "index.js").is_file()
        assert (modules / "thing" / "index.js").is_file()
        assert not (modules / "linked-outside").is_symlink()
        assert not (modules / ".vite").exists()
        assert not (modules / ".pnpm").exists()
        save(modules / ".vite" / "cache", "changed")
    assert (deps / ".vite" / "cache").read_text() == "data"


@pytest.mark.parametrize("ref", ["HEAD", "worktree"])
@pytest.mark.parametrize("setting", ["MAX_FILES", "MAX_TOTAL_BYTES", "MAX_FILE_BYTES"])
def test_snapshot_limits(tmp_path, repo, monkeypatch, ref, setting):
    previous = set(tmp_path.iterdir())
    monkeypatch.setattr(src.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(src, setting, 1)
    with pytest.raises(SnapshotError), snapshot(repo, ref):
        pass
    assert set(tmp_path.iterdir()) == previous


def test_unsafe_paths_unsupported_ref_and_unborn_head(tmp_path):
    git(tmp_path, "init", "-q")
    assert describe(tmp_path)["head"] is None
    with pytest.raises(SnapshotError), snapshot(tmp_path, "HEAD"):
        pass
    with pytest.raises(SnapshotError), snapshot(tmp_path, "../"):
        pass
    save(tmp_path / ".ssh" / "notes")
    with pytest.raises(SnapshotError), snapshot(tmp_path / ".ssh"):
        pass
    for bad in [
        b"../../file",
        b"dir/../../tmp",
        b"/abs",
        b"./file",
        b"\x00",
        b"\n",
        b"\xfe",
        b".git/config",
        b"key.p8",
        b"key.KEY",
        b"report/credentials.dev.json",
        b"report/token.json",
        b"report/serviceAccountKey.json",
        b"report/.pgpass",
        b"src/.ENV.foo",
        b"token/secret-key.json",
    ]:
        assert src._path(bad) is None
