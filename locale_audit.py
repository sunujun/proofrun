"""Inspect translation resources locally, returning keys but never translated values."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_MAX_SIZE = 2 * 1024 * 1024
_MAX_KEYS = 20000
_INVALID = "번역 자료의 형식, 크기(최대 2MB), 중복 키와 경로를 확인하세요."
_BLOCKED = {
    "node_modules",
    "vendor",
    "pods",
    "venv",
    "env",
    "build",
    "dist",
    "target",
    "coverage",
    "site-packages",
    "__pycache__",
    "artifacts",
    "deriveddata",
}
_FOLDERS = {
    "locale",
    "locales",
    "lang",
    "langs",
    "languages",
    "translations",
    "translation",
    "i18n",
    "l10n",
    "messages",
}
_EXCLUDE = re.compile(
    r"(?:^|[-._])(?:package|config|lock|manifest|metadata|env|secrets?|tokens?|credentials?|keys?|google-services|firebase)(?:[-._]|$)",
    re.IGNORECASE,
)
_LANGUAGE = re.compile(r"[a-z]{2}(?:[-_][A-Za-z0-9]{2,8})*(?:\.[\w-]+)?")
_SAFE = re.compile(r"[\w.-][\w. -]{0,127}")
_ANDROID = re.compile(r"values(?:-[\w+]+)*")


def _allowed(relative: str) -> bool:
    if not isinstance(relative, str) or len(relative) > 480:
        return False
    parts = relative.split("/")
    if any(
        not _SAFE.fullmatch(p)
        or p.startswith(".")
        or p.casefold() in _BLOCKED
        or _EXCLUDE.search(p)
        for p in parts
    ):
        return False
    file = Path(relative)
    folders = {p.lower() for p in parts[:-1]}
    if file.suffix == ".json":
        return bool(folders.intersection(_FOLDERS) or _LANGUAGE.fullmatch(file.stem))
    if file.name == "strings.xml":
        return bool(_ANDROID.fullmatch(file.parent.name))
    if file.suffix == ".strings":
        return file.parent.name.endswith(".lproj") or bool(
            folders.intersection(_FOLDERS) or _LANGUAGE.fullmatch(file.stem)
        )
    return False


def _order(relative):
    korean = re.search(r"(?:^|/|values-)ko(?:[-_.\/]|$)", relative)
    english = re.search(r"(?:^|/|values-)en(?:[-_.\/]|$)", relative)
    return (
        0 if korean or relative.endswith("values/strings.xml") else 1 if english else 2,
        relative,
    )


def discover(root: Path) -> list[str]:
    """Offer safe resources from the project, skipping dependencies and links."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise RuntimeError(_INVALID)
    paths = []
    for directory, dirs, files in os.walk(root):
        prefix = Path(directory)
        dirs[:] = [
            name
            for name in dirs
            if not name.startswith(".")
            and name.casefold() not in _BLOCKED
            and not (prefix / name).is_symlink()
        ]
        for file in files:
            if not file.endswith((".json", ".strings", "strings.xml")):
                continue
            path = prefix / file
            rel = path.relative_to(root).as_posix()
            if not _allowed(rel):
                continue
            try:
                meta = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(meta.st_mode) and 0 < meta.st_size <= _MAX_SIZE:
                paths.append(rel)
    return sorted(paths, key=_order)


def _read(root: Path, relative: str) -> str:
    # Revalidate at read time. Open each path segment relative to the previous
    # directory descriptor, refusing links even if discovery raced a save.
    if not _allowed(relative):
        raise ValueError
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open(root, flags | os.O_DIRECTORY)
    try:
        *parts, filename = relative.split("/")
        for component in parts:
            parent = directory
            directory = os.open(component, flags | os.O_DIRECTORY, dir_fd=parent)
            os.close(parent)
        fd = os.open(filename, flags | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError
            raw = stream.read(_MAX_SIZE + 1)
    finally:
        os.close(directory)
    if not raw or len(raw) > _MAX_SIZE:
        raise ValueError
    return raw.decode(
        "utf-16" if raw.startswith((b"\xfe\xff", b"\xff\xfe")) else "utf-8-sig"
    )


def _unique(pairs):
    result = {}
    for key, val in pairs:
        if not key.strip() or key in result or len(result) >= _MAX_KEYS:
            raise ValueError
        result[key] = val
    return result


def _flatten(data, key="", depth=0):
    if depth > 28 or len(key) > 1024:
        raise ValueError
    if isinstance(data, dict):
        for child, obj in data.items():
            yield from _flatten(obj, f"{key}.{child}" if key else child, depth + 1)
    elif isinstance(data, list):
        for i, obj in enumerate(data):
            yield from _flatten(obj, f"{key}[{i}]", depth + 1)
    elif data is None or isinstance(data, str):
        yield key, (data or "", True)
    else:
        raise ValueError


def _android(text):
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.IGNORECASE):
        raise ValueError
    resources = ET.fromstring(text)
    if resources.tag != "resources":
        raise ValueError
    for el in resources:
        if el.get("translatable") == "false":
            continue
        name = el.get("name", "")
        if el.tag == "string" or (el.tag == "item" and el.get("type") == "string"):
            items = [(name, el)]
        elif el.tag in {"string-array", "plurals"}:
            items = []
            for i, node in enumerate(el):
                if node.tag != "item":
                    raise ValueError
                suffix = str(i) if el.tag == "string-array" else node.attrib["quantity"]
                items.append((f"{name}[{suffix}]", node))
        else:
            continue
        if not name:
            raise ValueError
        for key, node in items:
            raw = "".join(node.itertext()).strip()
            if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
                raw = raw[1:-1]
            yield key, (raw, node.get("formatted", el.get("formatted")) != "false")


_IOS = re.compile(r'\s+|//[^\r\n]*|/\*.*?\*/|[=;]|"(?:[^"\\]|\\.)*"', re.DOTALL)


def _ios(text):
    tokens = []
    cursor = 0
    for match in _IOS.finditer(text):
        if match.start() != cursor:
            raise ValueError
        cursor = match.end()
        token = match.group()
        if token.isspace() or token.startswith("/"):
            continue
        tokens.append(token)
        if len(tokens) == 4:
            key, assign, value, end = tokens
            if (
                assign != "="
                or end != ";"
                or not key.startswith('"')
                or not value.startswith('"')
            ):
                raise ValueError
            yield (
                json.loads(key.replace(r"\U", r"\u")),
                (json.loads(value.replace(r"\U", r"\u")), True),
            )
            tokens = []
    if cursor != len(text) or tokens:
        raise ValueError


def _load(root, path):
    text = _read(root, path)
    if path.endswith(".strings"):
        return _unique(_ios(text))
    if path.endswith(".xml"):
        return _unique(_android(text))
    obj = json.loads(text, object_pairs_hook=_unique)
    if not isinstance(obj, dict):
        raise TypeError
    return _unique(_flatten(obj))


_I18N = re.compile(r"\{\{\s*(-\s*)?([\w.$-]+)\s*(?:,([^{}]*))?\}\}")
_ICU = re.compile(r"\{\s*([\w.$-]+)\s*(?:,\s*([a-zA-Z]+)\s*)?([},])")
_OPTION = re.compile(r"\s*(?:=?-?[\w.-]+)\s*\{")
_PRINTF = re.compile(
    r"%(?:(\d+)\$)?([-+#',<]*)(\*|\d+)?(?:\.(\*|\d+))?(hh|ll|[hlLjqz])?([tT][a-zA-Z]|[@diuoxXfFeEgGaAcCsbBSp])"
)


def _contract(text, formatted):
    """Compare binding names and types, not translated wording or word order."""
    names = set()
    index = 0
    last = None

    def walk(pos, depth):
        nonlocal index, last
        if depth > 20:
            raise ValueError
        while pos < len(text):
            c = text[pos]
            if c == "\\" or text.startswith(("%%", "''"), pos):
                pos += 2
                continue
            if c == "'" and text.startswith(("'{", "'}", "'#"), pos):
                end = text.find("'", pos + 2)
                if end >= 0:
                    pos = end + 1
                    continue
            if c == "%":
                match = _PRINTF.match(text, pos) if formatted else None
                if match:
                    slot, flags, width, precision, length, typ = match.groups()
                    for argument in (width, precision):
                        if argument == "*":
                            index += 1
                            names.add(("printf", str(index), "d"))
                    if not slot:
                        if "<" in flags:
                            slot = last
                        else:
                            index += 1
                            slot = str(index)
                    last = slot
                    names.add(("printf", slot, (length or "") + typ))
                    pos = match.end()
                    continue
            if c == "}" and depth:
                return pos + 1
            if c == "{":
                tag = _I18N.match(text, pos)
                if tag:
                    names.add(
                        (
                            "i18next",
                            (tag[1] or "").strip(),
                            tag[2],
                            (tag[3] or "").strip(),
                        )
                    )
                    pos = tag.end()
                    continue
                head = _ICU.match(text, pos)
                if head:
                    key, kind, delimiter = head.groups()
                    kind = (kind or "").lower()
                    names.add(("icu", key, kind))
                    pos = head.end()
                    if delimiter == "}":
                        continue
                    if kind not in {"plural", "selectordinal", "select"}:
                        end = text.find("}", pos)
                        if end < 0:
                            raise ValueError
                        pos = end + 1
                        continue
                    offset = re.compile(r"\s*offset:\s*\d+").match(text, pos)
                    if offset:
                        pos = offset.end()
                    other = False
                    while branch := _OPTION.match(text, pos):
                        other |= (
                            branch.group().strip().removesuffix("{").strip() == "other"
                        )
                        pos = walk(branch.end(), depth + 1)
                    while pos < len(text) and text[pos].isspace():
                        pos += 1
                    if not other or pos >= len(text) or text[pos] != "}":
                        raise ValueError
                    pos += 1
                    continue
                if text.startswith("{{", pos):
                    raise ValueError
            pos += 1
        if depth:
            raise ValueError
        return pos

    walk(0, 0)
    return names


def _display(key):
    # i18next can use the source sentence as a key. Never echo free text.
    if (
        len(key) <= 128
        and not key.startswith(("/", "."))
        and re.fullmatch(r"[\w.\[\]:/-]+", key)
        and not re.search(
            r"[A-Za-z0-9]{32,}|(?:^|[.])(?:(?:sk|ghp|gho|xoxb)[_-]|AIza|AKIA)", key
        )
    ):
        return key
    return "key-" + hashlib.sha256(key.encode()).hexdigest()[:10]


def audit(root: Path, base: str, target: str) -> dict:
    """Count valid shared keys; extra target keys do not increase the total."""
    try:
        root = Path(root)
        if base == target:
            raise ValueError
        source = _load(root, base)
        other = _load(root, target)
        if not source:
            raise ValueError
        counts = {
            "total": len(source),
            "matched": 0,
            "missing": 0,
            "extra": 0,
            "empty": 0,
            "placeholder": 0,
        }
        issues = []
        for key in sorted(source.keys() | other.keys()):
            if key not in other:
                kind = "missing"
            elif key not in source:
                kind = "extra"
            elif not other[key][0].strip().strip("\u200b\ufeff").strip():
                kind = "empty"
            else:
                try:
                    kind = (
                        "matched"
                        if _contract(*source[key]) == _contract(*other[key])
                        else "placeholder"
                    )
                except ValueError:
                    kind = "placeholder"
            counts[kind] += 1
            if kind != "matched":
                issues.append({"key": _display(key), "kind": kind})
        return {"base": base, "target": target, "counts": counts, "issues": issues}
    except (OSError, ValueError, TypeError, KeyError, RecursionError, ET.ParseError):
        raise RuntimeError(_INVALID) from None


def main():
    cli = argparse.ArgumentParser(
        description="JSON, Android XML, iOS .strings 번역 키와 치환자 비교"
    )
    cli.add_argument("root", type=Path)
    cli.add_argument("base")
    cli.add_argument("target")
    args = cli.parse_args()
    try:
        result = audit(args.root, args.base, args.target)
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    sys.exit(main())
