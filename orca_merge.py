"""Read-only integration previews for selected worktrees of a trusted repo.

Only Git plumbing reads the repository. Never stage, switch, or merge branches.
Use merge-file on scratch files, not merge/merge-tree with project merge drivers.
The runner must still treat the resulting tests as executable project code.
"""

import hashlib
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import snapshots as src


class MergeError(ValueError):
    def __init__(self, message, conflicts=()):
        super().__init__(message)
        self.conflicts = sorted(set(conflicts))


class DriftError(MergeError):
    """A result calculated for a prior state must not enter history."""

    def __init__(self, *roots, phase="통합 검증"):
        # Link labels can contain absolute paths. Show only the directory names.
        names = ", ".join(f"‘{root.name}’" for root in roots)
        super().__init__(
            f"{phase} 중 {names} 작업 폴더의 파일, 브랜치 또는 커밋이 바뀌었습니다. "
            "새로고침 후 다시 검증하세요."
        )


@dataclass(frozen=True)
class _File:
    oid: bytes
    executable: bool
    root: Path | None = field(default=None, compare=False)


@dataclass(frozen=True)
class _Identity:
    common: Path
    prefix: bytes
    head: str
    branch: str | None
    git_dir: bytes


@dataclass(frozen=True)
class _Revision:
    identity: _Identity
    digest: str


def _identity(root):
    # One read per tree, including the ref (a same-commit branch switch matters).
    if not src._git_marker(root):
        raise MergeError("Git 워크트리 폴더만 통합할 수 있습니다.")
    data = src._git(
        root,
        "rev-parse",
        "--path-format=absolute",
        "--show-prefix",
        "--git-common-dir",
        "HEAD^{commit}",
        "--symbolic-full-name",
        "HEAD",
        "--absolute-git-dir",
        optional=True,
    )
    fields = (data or b"").removesuffix(b"\n").split(b"\n")
    if len(fields) != 5:
        raise MergeError(
            "각 작업 폴더에 기준 커밋이 필요합니다. 경로의 줄바꿈도 확인하세요."
        )
    prefix, common, head, branch, git_dir = fields
    return _Identity(
        Path(os.fsdecode(common)).resolve(),
        prefix,
        head.decode("ascii"),
        None
        if branch == b"HEAD"
        else branch.removeprefix(b"refs/heads/").decode("utf8", "replace"),
        git_dir,
    )


def _revision(root, identity=None):
    with _errors():
        root = src._root(root)
        identity = identity or _identity(root)
        paths = src._working_paths(root, identity.prefix, check_index=True)
        return _Revision(
            identity, src._snapshot_paths(root, None, identity.head, paths)
        )


def _base_files(root, base):
    raw = src._git(root, "ls-tree", "-rlz", base, "--", ".")
    files = {}
    total = 0
    for line in raw.split(b"\0"):
        if not line:
            continue
        info, path = line.split(b"\t", 1)
        mode, kind, oid, length = info.split()
        name = src._path(path)
        if name and kind == b"blob" and mode in (b"100644", b"100755"):
            if not length.isdigit():
                raise MergeError("공통 커밋의 원본 파일이 없습니다.")
            total += int(length)
            src._limit(len(files) + 1, total, int(length))
            files[name] = _File(oid, mode == b"100755")
    return files


def _read(root, name, algorithm, expected=None):
    # Use the same no-follow open and exclusions as ordinary Proofrun snapshots.
    with src._regular(root, name) as stream:
        if stream is None:
            return None, None
        info = os.fstat(stream.fileno())
        if expected is not None and expected != src._signature(info):
            raise DriftError(root)
        src._limit(1, info.st_size, info.st_size)
        data = stream.read(info.st_size + 1)
        if len(data) != info.st_size or src._signature(
            os.fstat(stream.fileno())
        ) != src._signature(info):
            raise DriftError(root)
    # Raw Git blob ids avoid git add, user clean filters, and index writes.
    h = hashlib.new(algorithm, b"blob %d\0" % len(data), usedforsecurity=False)
    h.update(data)
    return _File(h.hexdigest().encode(), bool(info.st_mode & 0o111), root), data


@lru_cache(maxsize=64000)
def _listing_entry(root, name, algorithm, signature):
    """Keep only blob identifiers, never file contents. Integration bypasses this."""
    entry, _ = _read(root, name, algorithm, signature)
    if entry is None:
        raise DriftError(root)
    return entry


def _inventory(root, prefix, algorithm, *, listing=False):
    files = {}
    total = 0
    for name in src._working_paths(root, prefix):
        if listing:
            with src._regular(root, name) as stream:
                if stream is None:
                    continue
                info = os.fstat(stream.fileno())
            size = info.st_size
            entry = _listing_entry(root, name, algorithm, src._signature(info))
        else:
            entry, data = _read(root, name, algorithm)
            if entry is None:
                continue
            size = len(data)
            del data
        total += size
        src._limit(len(files) + 1, total, size)
        files[name] = entry
    return files


def describe(root: Path, base: str | None = None, *, identity=None) -> dict:
    """Compare actual source files with a commit, without git status clean filters."""
    with _errors():
        root = src._root(root)
        identity = identity or _identity(root)
        head, prefix = identity.head, identity.prefix
        revision = head if base is None else base
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
            raise MergeError("기준 커밋 정보를 확인하세요.")
        old = _base_files(root, revision)
        current = _inventory(
            root, prefix, "sha1" if len(head) == 40 else "sha256", listing=True
        )
        # A prior pass belongs to exact file content, even with an unchanged HEAD.
        digest = hashlib.sha256()
        for name, entry in sorted(current.items()):
            digest.update(
                name.encode("utf8") + b"\0" + entry.oid + bytes([entry.executable])
            )
        return {
            "fingerprint": digest.hexdigest(),
            "head": head,
            "branch": identity.branch,
            "changes": [
                {"path": name}
                for name in sorted(old.keys() | current.keys())
                if old.get(name) != current.get(name)
            ],
        }


def _bytes(entry, name):
    actual, data = _read(entry.root, name, "sha1" if len(entry.oid) == 40 else "sha256")
    if actual != entry:
        raise DriftError(entry.root)
    return data


def _merge_text(scratch, left, base, right):
    if max(map(len, (left, base, right))) > 8 * 1024**2:
        return None
    for filename, data in (("left", left), ("base", base), ("right", right)):
        (scratch / filename).write_bytes(data)
    result = subprocess.run(
        ["git", "merge-file", "-p", "left", "base", "right"],
        cwd=scratch,
        env={
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CEILING_DIRECTORIES": str(scratch.parent),
        },
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=12,
        check=False,
    )
    return result.stdout if result.returncode == 0 else None


def _content(root, scratch, name, base, edits):
    """Return merged content/mode or None for an unresolved conflict."""
    if None in edits:
        return None
    executable = edits[0].executable
    variants = {}
    for edit in edits:
        if base and edit.executable != base.executable:
            executable = edit.executable
        if base is None and edit.executable != executable:
            return None
        if base is None or edit.oid != base.oid:
            variants[edit.oid] = edit
    if len(variants) <= 1:
        return _bytes(next(iter(variants.values()), edits[0]), name), executable
    if base is None:  # Two different additions, no shared text to merge against.
        return None
    original = src._git(root, "cat-file", "blob", base.oid.decode())
    changed = iter(variants.values())
    current = _bytes(next(changed), name)
    for edit in changed:
        current = _merge_text(scratch, current, original, _bytes(edit, name))
        if current is None:
            return None
    return current, executable


def _revisions(roots, expected=None, *, phase="통합 검증"):
    actual = [_revision(root) for root in roots]
    if expected is not None:
        changed = [
            root
            for root, before, now in zip(roots, expected, actual, strict=True)
            if before != now
        ]
        if changed:
            raise DriftError(*changed, phase=phase)
    return actual


def _build(roots, scratch, expected):
    before = _revisions(roots, expected, phase="개별 검증")
    identities = [row.identity for row in before]
    if len({(i.common, i.prefix) for i in identities}) != 1:
        raise MergeError("같은 저장소의 같은 하위 경로에 있는 워크트리를 선택하세요.")
    if len({i.git_dir for i in identities}) != len(roots):
        raise MergeError("서로 다른 Git 워크트리를 선택하세요.")
    heads = [i.head for i in identities]
    bases = src._git(
        roots[0], "merge-base", "--all", "--octopus", *heads, optional=True
    )
    if not bases or len(bases.split()) != 1:
        raise MergeError("공통 기준 커밋을 하나로 결정할 수 없습니다.")
    base = bases.strip().decode()
    ancestor = _base_files(roots[0], base)
    trees = [
        _inventory(root, identities[0].prefix, "sha1" if len(base) == 40 else "sha256")
        for root in roots
    ]
    out = scratch / "source"
    out.mkdir()
    files, overlaps, conflicts = [], [], []
    total = count = 0
    for name in sorted(set(ancestor).union(*trees)):
        old = ancestor.get(name)
        edits = [t.get(name) for t in trees if t.get(name) != old]
        if edits:
            files.append(name)
        if len(edits) > 1:
            overlaps.append(name)
        if edits and not any(edits):  # deleted in one or more worktrees
            continue
        merged = _content(roots[0], scratch, name, old, edits or [trees[0][name]])
        if merged is None:
            conflicts.append(name)
            continue
        data, executable = merged
        count += 1
        total += len(data)
        src._limit(count, total, len(data))
        dest = out / name
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as f:
                f.write(data)
            if executable:
                dest.chmod(0o700)
        except (FileExistsError, NotADirectoryError, IsADirectoryError):
            conflicts.append(name)
    if conflicts:
        raise MergeError(
            "자동으로 합칠 수 없는 파일이 있습니다. 변경 내용을 확인하세요.", conflicts
        )

    def verify():
        _revisions(roots, before)

    verify()
    return {"root": out, "base": base, "files": files, "overlaps": overlaps}, verify


@contextmanager
def _errors():
    try:
        yield
    except src.SnapshotError as exc:
        raise MergeError(str(exc)) from None
    except (OSError, subprocess.TimeoutExpired):
        raise MergeError(
            "통합 사본을 만들 수 없습니다. 파일 상태와 접근 권한을 확인하세요."
        ) from None


@contextmanager
def combined(paths: list[Path], *, expected=None):
    """Yield a disposable integration root. Only publish results after exit."""
    if not 2 <= len(paths) <= 6:
        raise MergeError("통합할 워크트리를 2~6개 선택하세요.")
    with tempfile.TemporaryDirectory(prefix="proofrun-combined-") as folder:
        with _errors():
            roots = [src._root(p) for p in paths]
            if len(set(roots)) != len(paths):
                raise MergeError("서로 다른 작업 폴더를 선택하세요.")
            scratch = Path(folder).resolve()
            if any(scratch.is_relative_to(root) for root in roots):
                raise MergeError("임시 폴더 바깥의 프로젝트를 선택하세요.")
            report, verify = _build(roots, scratch, expected)
        yield report
        with _errors():
            verify()
