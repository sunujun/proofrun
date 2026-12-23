"""Copy a trusted npm install into a sibling worktree. Never run install scripts."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"npm 파일을 확인하세요. {path}")
    return path.read_bytes()


def manifest(root):
    return (_read(root / "package.json"), _read(root / "package-lock.json"))


def _check_install(modules, files):
    if modules.is_symlink() or not modules.is_dir():
        raise ValueError(f"독립된 node_modules 폴더가 필요합니다. {modules}")
    try:
        package, lock = map(json.loads, files)
        expected = lock["packages"]
        installed = json.loads(_read(modules / ".package-lock.json"))["packages"]
        if package.get("workspaces") or any(
            package.get(k) != expected[""].get(k)
            for k in ("dependencies", "devDependencies", "optionalDependencies")
        ):
            raise ValueError("단일 npm 패키지의 package-lock.json을 확인하세요.")
        for key, spec in expected.items():
            if not key:
                continue
            if (
                not key.startswith("node_modules/")
                or ".." in Path(key).parts
                or spec.get("link")
            ):
                raise ValueError("워크스페이스나 로컬 링크 패키지는 직접 설치하세요.")
            if not spec.get("optional") and (
                key not in installed
                or not (modules.parent / key / "package.json").is_file()
            ):
                raise ValueError(f"필수 패키지가 없습니다. {key}")
        for key, spec in installed.items():
            if key not in expected or any(
                spec.get(k) != expected[key].get(k) for k in ("version", "integrity")
            ):
                raise ValueError(f"설치 버전과 package-lock.json이 다릅니다. {key}")
    except (TypeError, KeyError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError("npm의 package-lock.json과 설치 정보를 확인하세요.") from exc


def _check_tree(folder, root, ignored=()):
    # Never follow links while walking. Relative .bin links must still resolve
    # inside the staged copy after caches have been excluded.
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.name in ignored:
                continue
            if entry.name == ".npmrc" or entry.name.startswith(".env"):
                raise ValueError("의존성에 환경설정 파일이 있습니다. 직접 설치하세요.")
            if entry.is_symlink():
                path = Path(entry.path)
                if os.path.isabs(os.readlink(path)) or not path.resolve(
                    strict=True
                ).is_relative_to(root):
                    raise ValueError(f"독립적으로 복사할 수 없는 링크입니다. {path}")
            elif entry.is_dir():
                _check_tree(entry.path, root)
            elif not entry.is_file():
                raise ValueError(f"일반 파일만 복사할 수 있습니다. {entry.path}")


def _copy(source, stage):
    # Keep npm's executable links and installation records, skip tool caches.
    ignored = {p.name for p in source.glob(".*")} - {".bin", ".package-lock.json"}
    if source.is_symlink():
        raise ValueError("node_modules 링크는 복사할 수 없습니다.")
    _check_tree(source, source, ignored)
    if sys.platform == "darwin":
        stage.mkdir()
        sources = [p for p in source.iterdir() if p.name not in ignored]
        try:
            subprocess.run(
                ["/bin/cp", "-cRP", *sources, stage],
                check=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=120,
            )
            return
        except (OSError, subprocess.SubprocessError):
            shutil.rmtree(stage)
    shutil.copytree(
        source,
        stage,
        symlinks=True,
        ignore=lambda directory, names: ignored if Path(directory) == source else (),
    )


def check_source(root):
    files = manifest(root)
    _check_install(root / "node_modules", files)
    return files


def copy_deps(root, folder, files):
    target = folder / "node_modules"
    if os.path.lexists(target):
        raise ValueError(f"기존 node_modules를 덮어쓰지 않습니다. {target}")
    if manifest(folder) != files:
        raise ValueError("두 폴더의 package.json과 package-lock.json이 같아야 합니다.")
    with TemporaryDirectory(dir=folder, prefix=".proofrun-deps-") as temp:
        stage = Path(temp) / "node_modules"
        _copy(root / "node_modules", stage)
        _check_tree(stage, stage)
        _check_install(stage, files)
        if (
            manifest(root) != files
            or manifest(folder) != files
            or os.path.lexists(target)
        ):
            raise ValueError("복사 중 의존성이 바뀌었습니다. 설치 상태를 확인하세요.")
        stage.rename(target)
