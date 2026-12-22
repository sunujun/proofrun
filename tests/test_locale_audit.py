import json
import subprocess
import sys
from pathlib import Path

import pytest

import locale_audit as audit

KO = "locales/ko.json"
EN = "locales/en.json"


def put(root, name, value, encoding="utf-8"):
    file = root / name
    file.parent.mkdir(exist_ok=True, parents=True)
    file.write_text(value if isinstance(value, str) else json.dumps(value), encoding)
    return file


def test_included_sample():
    root = Path(__file__).resolve().parent.parent / "examples/order-service"
    assert audit.discover(root) == [KO, EN]
    report = audit.audit(root, KO, EN)
    assert report["counts"] == {
        "total": 7,
        "matched": 4,
        "missing": 1,
        "extra": 1,
        "empty": 1,
        "placeholder": 1,
    }
    assert {x["kind"]: x["key"] for x in report["issues"]} == {
        "missing": "order.cancel",
        "placeholder": "order.status",
        "extra": "order.legacy",
        "empty": "order.tracking",
    }


def test_nested_and_opaque(tmp_path):
    put(
        tmp_path,
        KO,
        {
            "nested": {"data": ["{{name}}", "secret-value", "a"]},
            "active": "secret",
            "Please enter password": "one",
        },
    )
    put(
        tmp_path,
        EN,
        {
            "nested": {"data": ["{{ user }}", "secret-other", None]},
            "active": "  ",
            "extra": "zzzz",
        },
    )
    r = audit.audit(tmp_path, KO, EN)
    assert r["counts"] == {
        "total": 5,
        "matched": 1,
        "empty": 2,
        "extra": 1,
        "missing": 1,
        "placeholder": 1,
    }
    assert all(set(x) == {"key", "kind"} for x in r["issues"])
    raw = json.dumps(r)
    assert "secret" not in raw and "password" not in raw and "zzzz" not in raw


@pytest.mark.parametrize(
    "a,b,valid",
    [
        ("{{ user.name }}", "{{user.name}}", True),
        ("{{ user }}", "{{- user}}", False),
        ("{{ user }}", "{{ user }", False),
        ("Dear {name} on {today, date, long}", "{today,date} {name}", True),
        ("{total,number}", "{total}", False),
        (
            "{count, plural, other {#개 {user}}}",
            "{count,plural,one {One for {user}} other {# for {user}}}",
            True,
        ),
        (
            "{count, plural, other {#개 {user}}}",
            "{count,plural,one {One for {someone}} other {# for {user}}}",
            False,
        ),
        ("{count,plural,other {#}}", "{count,plural,one {One}}", False),
        ("%1$s %2$04d %%", "%2$d -- %1$s", True),
        ("%1$s %2$d", "%d %s", False),
        ("%s %d", "%1$s / %2$d", True),
        ("%1$s %2$s", "%s", False),
        ("cost %1$.02f", "%1$d", False),
        ("%ld %2$@", "%2$@ %1$ld", True),
        ("결제 50% 할인 %%", "Half off (50% discount)", True),
    ],
)
def test_parameters(a, b, valid, tmp_path):
    put(tmp_path, KO, {"x": a})
    put(tmp_path, EN, {"x": b})
    assert audit.audit(tmp_path, KO, EN)["counts"]["matched"] == int(valid)


def test_android(tmp_path):
    base = "app/src/main/res/values/strings.xml"
    target = "app/src/main/res/values-en/strings.xml"
    put(
        tmp_path,
        base,
        """<resources xmlns:xliff="urn:test">
     <string name="label">Hi <xliff:g id="name">%1$s</xliff:g></string>
     <string name="ignore" translatable="false">DO NOT STORE</string>
     <string name="cost" formatted="false">%s</string>
     <string-array name="tabs"><item>First</item><item>Second</item></string-array>
     <plurals name="count"><item quantity="other">%1$d</item></plurals>
    </resources>""",
    )
    put(
        tmp_path,
        target,
        """<resources>
     <string name="label">Hello %s</string>
     <string name="cost">total</string>
     <string-array name="tabs"><item>First</item><item></item></string-array>
     <plurals name="count"><item quantity="other">%1$s</item></plurals>
    </resources>""",
    )
    assert audit.discover(tmp_path) == [base, target]
    result = audit.audit(tmp_path, base, target)
    assert result["counts"]["matched"] == 3
    assert result["issues"] == [
        {"kind": "placeholder", "key": "count[other]"},
        {"kind": "empty", "key": "tabs[1]"},
    ]


def test_ios(tmp_path):
    base = "ko.lproj/Localizable.strings"
    target = "en.lproj/Localizable.strings"
    put(
        tmp_path,
        base,
        '/* 설명 */ "title" = "%@님";\n"cost"="%ld"; // 숨김\n',
        "utf-16",
    )
    put(tmp_path, target, '"title" = "%@"; /* comment */ "cost"="%@";', "utf-8-sig")
    assert audit.discover(tmp_path) == [base, target]
    assert audit.audit(tmp_path, base, target)["issues"] == [
        {"kind": "placeholder", "key": "cost"}
    ]


def test_discovery_and_paths(tmp_path):
    real = put(tmp_path, KO, {"x": "test"})
    put(tmp_path, EN, {"x": "test"})
    invalid = [
        "package.json",
        "locales/package-lock.json",
        ".env.json",
        "../ko.json",
        "locales/tokens.json",
        "node_modules/i18n/ko.json",
        "assets/project.json",
        "locales/.env.json",
        "i18n/symlink/ko.json",
        "locales/../locales/en.json",
        "locales/de.json",
        str(real),
    ]
    for path in invalid[:7]:
        if ".." not in path:
            put(tmp_path, path, {"x": "test"})
    (tmp_path / "i18n").mkdir()
    (tmp_path / "i18n/symlink").symlink_to(real.parent, target_is_directory=True)
    (tmp_path / "locales/de.json").symlink_to(real)
    assert audit.discover(tmp_path) == [KO, EN]
    for path in invalid:
        with pytest.raises(RuntimeError):
            audit.audit(tmp_path, KO, path)


@pytest.mark.parametrize(
    "path,bad",
    [
        (EN, '{"x": "wrong"'),
        (EN, '{"a":"red", "a":"green"}'),
        (EN, '{"a.b":"red","a":{"b":"green"}}'),
        (EN, '{"secret":"' + "x" * 2097152 + '"}'),
        ("en.lproj/Test.strings", '"x" = "oops"'),
        (
            "values-en/strings.xml",
            '<!DOCTYPE x [<!ENTITY secret SYSTEM "file:///not-opened">]><resources/>',
        ),
        ("values-en/strings.xml", '<resources><string name="x">oops</resources>'),
    ],
    ids=[
        "syntax",
        "duplicate",
        "collision",
        "too-big",
        "invalid-ios",
        "unsupported-xml",
        "broken-xml",
    ],
)
def test_invalid_inputs(tmp_path, path, bad):
    put(tmp_path, KO, {"x": "good"})
    put(tmp_path, path, bad)
    with pytest.raises(RuntimeError, match="번역 자료"):
        audit.audit(tmp_path, KO, path)


def test_cli(tmp_path):
    put(tmp_path, KO, {"x": "a"})
    put(tmp_path, EN, {"x": "b"})
    put(tmp_path, "locales/es.json", {})
    for path, expected in [(EN, 0), ("locales/es.json", 1), ("bad_path", 2)]:
        proc = subprocess.run(
            [sys.executable, audit.__file__, str(tmp_path), KO, path],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == expected
        assert ("error" in json.loads(proc.stdout)) == (expected == 2)
