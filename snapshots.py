"""Scoped project snapshots for Proofrun.

Only use with trusted projects. A temporary source copy does not sandbox code:
installed packages are linked, and a test process can access the local machine.
"""

import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

MAX_FILES = 20_000
MAX_FILE_BYTES = 64 * 1024**2
MAX_TOTAL_BYTES = 384 * 1024**2
_EXCLUDE = {
    ".git",
    ".svn",
    ".hg",
    ".bzr",
    ".idea",
    ".vscode",
    ".history",
    ".ds_store",
    ".gradle",
    ".kotlin",
    ".build",
    ".cache",
    ".tmp",
    ".temp",
    ".data",
    ".next",
    ".nuxt",
    ".output",
    ".svelte-kit",
    ".turbo",
    ".parcel-cache",
    ".yarn",
    ".pnpm-store",
    ".npm",
    ".vite",
    ".expo",
    ".vercel",
    ".serverless",
    ".angular",
    ".nyc_output",
    ".venv",
    "venv",
    ".tox",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "__pycache__",
    ".coverage",
    ".pg",
    ".postgres",
    ".hf",
    ".aws",
    ".ssh",
    ".gnupg",
    ".kube",
    ".docker",
    ".config",
    ".netrc",
    ".pgpass",
    ".htpasswd",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".yarnrc",
    ".yarnrc.yml",
    ".direnv",
    ".secrets",
    ".envrc",
    "node_modules",
    "dist",
    "build",
    "out",
    "target",
    "coverage",
    "artifacts",
    "deriveddata",
    "pods",
    "test-results",
    "playwright-report",
    "htmlcov",
    ".reports",
    ".dart_tool",
    ".expo-shared",
    "google-services.json",
    "googleservice-info.plist",
    "local.properties",
    "key.properties",
    "auth.json",
    "token.json",
    "tokens.json",
    "passwords.csv",
    "passwords.txt",
    "serviceaccountkey.json",
}
_SECRET = re.compile(
    r"(^|[-_.])(credentials?|secrets?|private[-_]?key|service[-_]?account|"
    r"api[-_]?keys?|access[-_]?tokens?|id_(rsa|dsa|ecdsa|ed25519))([._-]|$)"
)
# A suite about credentials must not disappear from an otherwise passing run.
# Only the final source filename can qualify, never a directory or data fixture.
_TEST_SOURCE = re.compile(
    r"(?:test_.+|.+_test)\.py|"
    r"(?:test-.+|.+[._-](?:test|spec))\.(?:[cm]?[jt]s|[jt]sx)"
)
_EXTENSIONS = (
    ".key",
    ".pem",
    ".der",
    ".p12",
    ".p8",
    ".pfx",
    ".jks",
    ".keystore",
    ".mobileprovision",
    ".pyc",
    ".log",
    ".tsbuildinfo",
    ".local",
    ".ldb",
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
    ".sqlite-wal",
    ".sqlite-shm",
    ".safetensors",
    ".tmp",
    ".swp",
    ".swo",
    "~",
)


class SnapshotError(RuntimeError):
    """Safe to display without exposing local absolute paths or subprocess logs."""


def _root(root):
    try:
        p = Path(root).expanduser()
        if p.is_symlink() or not p.is_dir():
            raise SnapshotError("심볼릭 링크가 아닌 실제 프로젝트 폴더를 선택하세요.")
        p = p.resolve(strict=True)
        if (
            p == Path.home()
            or p == p.parent
            or p == Path(tempfile.gettempdir()).resolve()
            or any(
                part.casefold()
                in {
                    ".git",
                    ".pg",
                    ".venv",
                    "node_modules",
                    ".ssh",
                    ".aws",
                    ".gnupg",
                    ".kube",
                    ".secrets",
                }
                for part in p.parts
            )
        ):
            raise SnapshotError("프로젝트 폴더만 지정하세요.")
        return p
    except OSError:
        raise SnapshotError("프로젝트 폴더에 접근할 수 없습니다.") from None


def _included(name, *, leaf=False):
    lower = name.casefold()
    return (
        name not in ("", ".", "..")
        and "/" not in name
        and "\\" not in name
        and name.isprintable()
        and lower not in _EXCLUDE
        and not lower.startswith((".env", ".#"))
        and not lower.endswith(_EXTENSIONS)
        and (
            not _SECRET.search(lower)
            or (leaf and _TEST_SOURCE.fullmatch(lower) is not None)
        )
    )


def _path(raw):
    try:
        name = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    parts = name.split("/")
    if _included(parts[-1], leaf=True) and all(_included(part) for part in parts[:-1]):
        return name
    return None


def _git(root, *args, data=None, optional=False):
    # Suppress optional index refresh writes, fsmonitor hooks and lazy object downloads.
    env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        LC_ALL="C",
    )
    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                *args,
            ],
            check=False,
            input=data or b"",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=root,
            env=env,
            timeout=25,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise SnapshotError(
            "Git 실행에 실패했습니다. 설치와 저장소 상태를 확인하세요."
        ) from None
    if result.returncode:
        if optional:
            return None
        raise SnapshotError("Git 자료를 읽을 수 없습니다. 저장소 상태를 확인하세요.")
    return result.stdout


def _git_marker(root):
    # A broken repository must not silently fall back to copying ignored files.
    for here in (root, *root.parents):
        marker = here / ".git"
        if marker.is_symlink():
            raise SnapshotError("심볼릭 링크로 연결된 .git은 지원하지 않습니다.")
        if marker.exists():
            return True
    return False


def _prefix(root):
    if _git_marker(root):
        return _git(root, "rev-parse", "--show-prefix").removesuffix(b"\n")
    return None


def _head(root):
    value = _git(root, "rev-parse", "--verify", "HEAD^{commit}", optional=True)
    return value.strip().decode("ascii") if value else None


def describe(root: Path) -> dict:
    """List project-relative working changes, including staged and untracked files."""
    root = _root(root)
    prefix = _prefix(root)
    if prefix is None:
        return {"git": False, "head": None, "branch": None, "changes": []}
    branch = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD", optional=True)
    raw = _git(
        root,
        "status",
        "-z",
        "--porcelain=v1",
        "--untracked-files=all",
        "--renames",
        "--ignore-submodules=all",
        "--",
        ".",
    )
    entries = iter(raw.split(b"\0"))
    changes = []
    for entry in entries:
        if not entry:
            continue
        flags, path = entry[:2], entry[3:]
        if b"R" in flags or b"C" in flags:
            next(entries, None)  # Porcelain -z emits the old name after the new name.
        if not path.startswith(prefix) or not (name := _path(path[len(prefix) :])):
            continue
        if flags == b"??":
            status = "untracked"
        elif b"U" in flags or flags in {b"DD", b"AA"}:
            status = "conflict"
        elif b"D" in flags:
            status = "deleted"
        elif b"R" in flags:
            status = "renamed"
        elif b"A" in flags or b"C" in flags:
            status = "added"
        else:
            status = "modified"
        changes.append({"path": name, "status": status})
        if len(changes) > MAX_FILES:
            raise SnapshotError(
                "변경 파일이 너무 많습니다. 더 작은 프로젝트 폴더를 지정하세요."
            )
    return {
        "git": True,
        "head": _head(root),
        "branch": branch.strip().decode("utf-8", "replace") if branch else None,
        "changes": changes,
    }


def _ungit(root):
    def failed(_error):
        raise SnapshotError("프로젝트의 일부 폴더를 읽을 수 없습니다.")

    for here, dirs, files in os.walk(root, onerror=failed, followlinks=False):
        path = Path(here)
        dirs[:] = sorted(
            name for name in dirs if _included(name) and not (path / name).is_symlink()
        )
        if ".git" in files or (path / ".git").exists():
            dirs.clear()
            continue
        for name in sorted(files):
            if _included(name, leaf=True):
                yield (path / name).relative_to(root).as_posix()


def _working_paths(root, prefix, *, check_index=False):
    if prefix is None:
        if (
            (root / ".gitignore").is_symlink()
            or not (root / ".gitignore").is_file()
            or not shutil.which("git")
        ):
            yield from _ungit(root)
            return
        # Respect .gitignore in unpacked archives without creating .git in the project.
        with tempfile.TemporaryDirectory(prefix="proofrun-ignore-") as folder:
            _git(root, "init", "--bare", "--quiet", folder)
            raw = _git(
                root,
                "--git-dir=" + folder,
                "--work-tree=" + str(root),
                "ls-files",
                "--others",
                "--exclude-standard",
                "-z",
                "--",
                ".",
            )
    else:
        raw = _git(
            root,
            "ls-files",
            *(["-t"] if check_index else []),
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
            "--",
            ".",
        )
    seen = set()
    for entry in raw.split(b"\0"):
        if check_index and entry:
            tag, entry = entry[:2], entry[2:]
            if tag == b"S ":
                raise SnapshotError(
                    "일부 파일만 체크아웃한 작업 폴더는 통합할 수 없습니다."
                )
            if tag == b"M ":
                raise SnapshotError("작업 폴더에 해결하지 않은 Git 충돌이 있습니다.")
            if tag not in (b"H ", b"? "):
                raise SnapshotError("Git 인덱스 상태를 확인하세요.")
        name = _path(entry) if entry else None
        if name and name not in seen:
            seen.add(name)
            yield name


@contextmanager
def _regular(root, name):
    # Do not follow a replaced parent directory even if Git still lists its children.
    parts = name.split("/")
    flags = os.O_NOFOLLOW | os.O_RDONLY
    directory = os.open(root, flags | os.O_DIRECTORY)
    fd = None
    try:
        try:
            for part in parts[:-1]:
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
                os.close(directory)
                directory = child
            if stat.S_ISREG(
                os.stat(parts[-1], dir_fd=directory, follow_symlinks=False).st_mode
            ):
                fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=directory)
        except (FileNotFoundError, NotADirectoryError):
            pass
    finally:
        os.close(directory)
    if fd is None:
        yield None
    else:
        with os.fdopen(fd, "rb") as stream:
            yield stream if stat.S_ISREG(os.fstat(fd).st_mode) else None


def _limit(count, total, size):
    if count > MAX_FILES or size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
        raise SnapshotError(
            "사본 한도(파일 2만 개, 개별 64MiB, 전체 384MiB)를 넘었습니다. 더 작은 폴더를 지정하세요."
        )


def _signature(info):
    return info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino


def _worktree(root, target=None):
    prefix = _prefix(root)
    head = _head(root) if prefix is not None else None
    return _snapshot_paths(root, target, head, _working_paths(root, prefix))


def _snapshot_paths(root, target, head, paths):
    digest = hashlib.sha256((head or "").encode())
    total = count = 0
    for name in paths:
        with _regular(root, name) as stream:
            if stream is None:
                continue
            info = os.fstat(stream.fileno())
            count += 1
            total += info.st_size
            _limit(count, total, info.st_size)
            digest.update(name.encode() + b"\0" + repr(_signature(info)).encode())
            if target is None:
                continue
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            remaining = info.st_size
            with dest.open("xb") as out:
                while remaining:
                    block = stream.read(min(remaining, 1024 * 1024))
                    if not block:
                        raise SnapshotError(
                            "사본 생성 중 파일이 변경됐습니다. 다시 실행하세요."
                        )
                    out.write(block)
                    remaining -= len(block)
            if _signature(os.fstat(stream.fileno())) != _signature(info):
                raise SnapshotError(
                    "사본 생성 중 파일이 변경됐습니다. 다시 실행하세요."
                )
            if info.st_mode & 0o111:
                dest.chmod(0o700)
    return digest.hexdigest()


def fingerprint(root: Path) -> str:
    """Metadata digest for polling. Skips the same files as a working snapshot."""
    try:
        return _worktree(_root(root))
    except OSError:
        raise SnapshotError("프로젝트 파일 변경을 확인하지 못했습니다.") from None


def _copy_blobs(root, target, batch):
    data = _git(
        root, "cat-file", "--batch", data=b"".join(oid + b"\n" for oid, *_ in batch)
    )
    offset = 0
    for oid, mode, size, name in batch:
        expected = oid + b" blob " + str(size).encode() + b"\n"
        start = offset + len(expected)
        end = start + size
        if data[offset:start] != expected or data[end : end + 1] != b"\n":
            raise SnapshotError("Git 파일 내용이 바뀌었거나 불완전합니다.")
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as out:
            out.write(memoryview(data)[start:end])
        if mode == b"100755":
            dest.chmod(0o700)
        offset = end + 1


def _committed(root, target):
    if _prefix(root) is None or not (oid := _head(root)):
        raise SnapshotError("비교할 HEAD 커밋이 없습니다.")
    listing = _git(root, "ls-tree", "-r", "-l", "-z", oid, "--", ".")
    total = count = buffered = 0
    batch = []
    for line in listing.split(b"\0"):
        if not line:
            continue
        meta, path = line.split(b"\t", 1)
        mode, kind, blob, length = meta.split()
        if (
            kind != b"blob"
            or mode not in (b"100644", b"100755")
            or not (name := _path(path))
        ):
            continue
        size = int(length)
        total += size
        count += 1
        _limit(count, total, size)
        if batch and (len(batch) >= 512 or buffered + size > 8 * 1024**2):
            _copy_blobs(root, target, batch)
            batch, buffered = [], 0
        batch.append((blob, mode, size, name))
        buffered += size
    if batch:
        _copy_blobs(root, target, batch)


def _packages(root, target):
    # A real node_modules directory in the copy keeps Vite's dot caches disposable.
    installed = root / "node_modules"
    if installed.is_symlink() or not installed.is_dir():
        return
    dest = target / "node_modules"
    dest.mkdir()
    for package in installed.iterdir():
        if not _included(package.name) or package.name.startswith("."):
            continue
        if package.is_symlink():
            try:
                linked = package.resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if not linked.is_relative_to(installed / ".pnpm") or not linked.is_dir():
                continue
            package_path = linked
        else:
            package_path = package
        if package_path.is_dir():
            (dest / package.name).symlink_to(package_path, target_is_directory=True)


@contextmanager
def prepare(root: Path, ref: str = "worktree"):
    """Yield (copy, worktree metadata digest) in one pass. HEAD has no digest."""
    if ref not in ("worktree", "HEAD"):
        raise SnapshotError("검증 대상은 worktree 또는 HEAD만 지원합니다.")
    root = _root(root)
    with tempfile.TemporaryDirectory(prefix="proofrun-src-") as folder:
        target = Path(folder).resolve()
        try:
            if target.is_relative_to(root):
                raise SnapshotError("임시 폴더 바깥의 프로젝트를 선택하세요.")
            if ref == "HEAD":
                _committed(root, target)
                digest = None
            else:
                digest = _worktree(root, target)
            _packages(root, target)
        except OSError:
            raise SnapshotError(
                "프로젝트 사본을 만들지 못했습니다. 접근 권한과 파일을 확인하세요."
            ) from None
        yield target, digest


@contextmanager
def snapshot(root: Path, ref: str = "worktree"):
    """Materialize the working files or exact checked-in blobs, never checkout."""
    with prepare(root, ref) as (target, _):
        yield target
