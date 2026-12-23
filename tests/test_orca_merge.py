"""All worktrees in this module are local, ephemeral fixtures."""

import subprocess
import sys
from pathlib import Path

import pytest

import snapshots
from orca_merge import MergeError, combined


def git(folder, *args):
    return (
        subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "user.name=Proofrun",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgSign=false",
                *args,
            ],
            cwd=folder,
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )


@pytest.fixture
def trees(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "app").mkdir()
    (repo / "app/amount.py").write_text("def amount():\n    return 10\n")
    (repo / "app/test_total.py").write_text(
        "from amount import amount\nassert amount() >= 5, 'minimum'\n"
    )
    (repo / ".gitignore").write_text("private/\n__pycache__/\n")
    (repo / ".env.test").write_text("local only")
    (repo / "notes").write_text("start\n1\n2\n3\nend\n")
    git(repo, "add", "--all")
    git(repo, "commit", "-qm", "baseline")
    a, b = tmp_path / "first branch", tmp_path / "second"
    for path in a, b:
        git(repo, "worktree", "add", "-q", "-b", path.name.replace(" ", "-"), str(path))
    return repo, a, b


def run_suite(root):
    return subprocess.run(
        [sys.executable, "-B", "test_total.py"],
        cwd=root / "app",
        capture_output=True,
        check=False,
    )


def test_green_separately_red_combined_no_changes_to_source(trees):
    repo, a, b = trees
    (a / "app/amount.py").write_text("def amount():\n    return 8\n")
    git(a, "commit", "-qam", "amount revision")
    (b / "app/test_total.py").write_text(
        "from amount import amount\nassert amount() >= 9, 'minimum'\n"
    )
    git(b, "add", "app/test_total.py")
    (b / "new name.py").write_text("# untracked\n")
    (b / "private").mkdir()
    (b / "private/cache").write_text("local only")
    (b / "alias").symlink_to(b / ".env.test")
    (b / "outside").symlink_to(repo, target_is_directory=True)

    def original():
        return [
            (
                git(p, "rev-parse", "HEAD"),
                git(p, "status", "--porcelain"),
                snapshots.fingerprint(p),
                (
                    Path(git(p, "rev-parse", "--absolute-git-dir")) / "index"
                ).read_bytes(),
            )
            for p in trees
        ]

    assert all(not run_suite(p).returncode for p in [a, b])
    untouched = original()
    with combined([a, b]) as report:
        root = report["root"]
        assert report["base"] == git(repo, "rev-parse", "HEAD")
        assert report["files"] == ["app/amount.py", "app/test_total.py", "new name.py"]
        assert report["overlaps"] == []
        assert (root / "new name.py").read_text() == "# untracked\n"
        assert not any(
            (root / name).exists()
            for name in [".env.test", ".git", "private", "alias", "outside"]
        )
        assert b"AssertionError: minimum" in run_suite(root).stderr
        (root / "app/amount.py").unlink()
    assert not root.exists()
    assert untouched == original()


def test_non_overlapping_edits_and_deleted_file(trees):
    repo, a, b = trees
    (a / "notes").write_text("A\n1\n2\n3\nend\n")
    (b / "notes").write_text("start\n1\n2\n3\nB\n")
    (b / "app/amount.py").unlink()
    (a / "script").write_text("#!/bin/sh\n")
    (a / "script").chmod(0o700)
    with combined([a, b, repo]) as report:
        assert report["overlaps"] == ["notes"]
        root = report["root"]
        assert (root / "notes").read_text() == "A\n1\n2\n3\nB\n"
        assert (root / "script").stat().st_mode & 0o111
        assert not (root / "app/amount.py").exists()


def test_conflicts_rejected_without_executing_custom_merge_driver(trees):
    repo, a, b = trees
    marker = repo / "executed"
    for p in a, b:
        (p / ".gitattributes").write_text("notes merge=custom filter=custom\n")
        (p / "notes").write_text(p.name)
    for config in ["merge.custom.driver", "filter.custom.clean", "core.fsmonitor"]:
        git(repo, "config", config, "touch " + str(marker))
    with pytest.raises(MergeError) as caught, combined([a, b]):
        pytest.fail("conflicting changes reached runner")
    assert caught.value.conflicts == ["notes"]
    assert not marker.exists()


def test_count_repository_and_subfolder_validation(trees, tmp_path):
    repo, a, b = trees
    other = tmp_path / "clone"
    git(repo, "clone", "--quiet", str(repo), str(other))
    for invalid in ([a], [a, a], [a, b / "app"], [a, other], [a] * 7):
        with pytest.raises(MergeError), combined(invalid):
            pytest.fail("invalid selection reached runner")
    (a / "app/amount.py").write_text("changed")
    with combined([a / "app", b / "app"]) as report:
        assert report["files"] == ["amount.py"]
        assert (report["root"] / "amount.py").read_text() == "changed"


def test_source_drift_invalidates_merge_and_cleans_temp(trees):
    _, a, b = trees
    with pytest.raises(MergeError, match="바뀌"), combined([a, b]) as report:
        root = report["root"]
        (b / "late").write_text("after start")
    assert not root.exists()


def test_limit_and_deletion_conflict(trees, monkeypatch):
    _, a, b = trees
    (a / "notes").unlink()
    (b / "notes").write_text("new text")
    with pytest.raises(MergeError) as caught, combined([a, b]):
        pytest.fail()
    assert caught.value.conflicts == ["notes"]
    monkeypatch.setattr(snapshots, "MAX_FILE_BYTES", 2)
    with pytest.raises(MergeError, match="한도"), combined([a, b]):
        pytest.fail()


def test_same_content_branch_switch_and_sparse_checkout(trees):
    _, a, b = trees
    with pytest.raises(MergeError, match="바뀌"), combined([a, b]):
        git(b, "switch", "-q", "-c", "other")
    git(a, "update-index", "--skip-worktree", "notes")
    with pytest.raises(MergeError, match="체크아웃"), combined([a, b]):
        pytest.fail()


def test_different_adds_conflict_identical_adds_merge(trees):
    _, a, b = trees
    for p in a, b:
        (p / "new").write_text("same")
    with combined([a, b]) as report:
        assert report["files"] == report["overlaps"] == ["new"]
        assert (report["root"] / "new").read_text() == "same"
    (a / "new").write_text("other")
    with pytest.raises(MergeError) as exc, combined([a, b]):
        pytest.fail()
    assert exc.value.conflicts == ["new"]


def test_directory_file_collision_and_consumer_failure(trees):
    _, a, b = trees
    (a / "new").write_text("a")
    (b / "new").mkdir()
    (b / "new/name").write_text("b")
    with pytest.raises(MergeError) as exc, combined([a, b]):
        pytest.fail()
    assert exc.value.conflicts
    (a / "new").unlink()
    with pytest.raises(OSError, match="consumer"), combined([a, b]) as report:
        raise OSError("consumer")
    assert not report["root"].exists()


def test_unmerged_index_rejected_and_detached_revision_valid(trees):
    repo, a, b = trees
    git(a, "switch", "--detach")
    (a / "notes").write_text("first")
    git(a, "commit", "-qam", "a")
    (b / "app/test_total.py").write_text("assert 1")
    git(b, "commit", "-qam", "b")
    with combined([a, b]) as report:
        assert report["base"] == git(repo, "rev-parse", "HEAD")
        assert report["files"] == ["app/test_total.py", "notes"]
    (b / "notes").write_text("second")
    git(b, "commit", "-qam", "conflict")
    with pytest.raises(subprocess.CalledProcessError):
        git(a, "merge", "--no-edit", git(b, "rev-parse", "HEAD"))
    assert git(a, "ls-files", "-u")
    with pytest.raises(MergeError, match="충돌"), combined([a, b]):
        pytest.fail()


def test_listing_reads_working_files_without_git_filters(trees):
    from orca_merge import describe

    repo, a, b = trees
    for p in a, b:
        (p / ".gitattributes").write_text("notes filter=custom\n")
    (a / "notes").write_text("edit!\n1\n2\n3\nend\n")
    (a / ".env").write_text("never")
    (a / "app/test_total.py").unlink()
    git(repo, "config", "filter.custom.clean", "touch invoked; cat")
    item = describe(a)
    assert not (a / "invoked").exists()
    assert item["head"] == git(a, "rev-parse", "HEAD")
    assert item["branch"] == "first-branch"
    assert [e["path"] for e in item["changes"]] == [
        ".gitattributes",
        "app/test_total.py",
        "notes",
    ]


def test_describe_common_base_and_listing_cache_invalidation(trees, monkeypatch):
    import orca_merge

    repo, a, b = trees
    base = git(repo, "rev-parse", "HEAD")
    (a / "notes").write_text("first\n")
    git(a, "commit", "-qam", "first")
    called = []
    orig = orca_merge._read

    def measured(*args):
        called.append(args[1])
        return orig(*args)

    monkeypatch.setattr(orca_merge, "_read", measured)
    assert not orca_merge.describe(a)["changes"]
    assert called
    called.clear()
    assert orca_merge.describe(a, base)["changes"] == [{"path": "notes"}]
    assert not called
    (a / "notes").write_text("other\n")
    assert orca_merge.describe(a)["changes"] == [{"path": "notes"}]
    assert called == ["notes"]
    (a / "notes").write_text((repo / "notes").read_text())
    assert not orca_merge.describe(a, base)["changes"]
    with pytest.raises(MergeError):
        orca_merge.describe(a, "--help")
    with combined([a, b]) as report:
        assert not report["files"]


def test_revision_combines_git_calls_and_preserves_snapshot_digest(trees, monkeypatch):
    import orca_merge

    _, a, _ = trees
    (a / "app" / "untracked with spaces").write_text("untracked")
    (a / "app" / "test_total.py").unlink()
    (a / "app" / ".env").write_text("ignored")
    commands = []
    original = snapshots._git

    def counted(root, *args, **kwargs):
        commands.append(args[0])
        return original(root, *args, **kwargs)

    monkeypatch.setattr(snapshots, "_git", counted)
    rev = orca_merge._revision(a / "app")
    assert commands == ["rev-parse", "ls-files"]
    assert rev.digest == snapshots.fingerprint(a / "app")
    assert rev.identity.prefix == b"app/"
    assert rev.identity.branch == "first-branch"
