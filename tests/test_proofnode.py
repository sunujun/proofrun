"""Adapter acceptance fixtures. Nothing here installs packages or runs npm scripts."""

import json
import shutil

import pytest

import proofnode

NODE = shutil.which("node")
native = pytest.mark.skipif(not NODE, reason="Node is unavailable")


def test_detection_does_not_execute_package_scripts(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "scripts": {"test": "vitest run && touch unexpected"},
                "devDependencies": {"vitest": "^4.0.0"},
            }
        )
    )
    assert proofnode.available(tmp_path) == ["vitest"]
    with pytest.raises(RuntimeError, match="vitest|Node.js"):
        proofnode.run(tmp_path, "vitest")
    assert not (tmp_path / "unexpected").exists()
    (tmp_path / "package.json").write_text('{"jest":{"preset":"react-native"}}')
    assert proofnode.available(tmp_path) == ["jest"]
    (tmp_path / "package.json").write_text('{"scripts":{"test":"node --test"}}')
    assert proofnode.available(tmp_path) == ["node"]
    (tmp_path / "package.json").write_text("malformed")
    assert proofnode.available(tmp_path) == []
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "suite.test.cjs").write_text("")
    assert proofnode.available(tmp_path) == ["node"]
    with pytest.raises(RuntimeError):
        proofnode.run(tmp_path, "node ; touch unexpected")


@native
def test_node_real_mixed_results_and_stable_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("API_KEY", "private-word")
    monkeypatch.setenv("NODE_OPTIONS", "--fake-argument")
    root = tmp_path / "project space"
    root.mkdir()
    (root / "calculations.test.mjs").write_text("""
    import { describe, it } from 'node:test';
    import assert from 'node:assert/strict';
    console.log('{"success":true}');
    describe("기본 연산",()=>{
      it('반복',()=>assert.equal(process.env.API_KEY,undefined));
      it('반복',()=>assert.ok(true));
      it.skip('생략',()=>{});
      it.todo('작업 예정');
      it('오류 '+process.cwd()+' token=private-word',()=>{
        throw new TypeError('private-word /private/path/session')
      });
    });
    """)
    result = proofnode.run(root, "node")
    assert result["framework"] == "node" and result["durationMs"] > 0
    tests = result["tests"]
    assert sorted(r["status"] for r in tests) == [
        "failed",
        "passed",
        "passed",
        "skipped",
        "skipped",
    ]
    assert len({r["id"] for r in tests}) == 5
    assert all(r["name"].startswith("기본 연산") for r in tests)
    assert all(r["file"] == "calculations.test.mjs" for r in tests)
    assert any("TypeError" in r["message"] for r in tests)
    assert "private-word" not in json.dumps(result) and "/private/" not in json.dumps(
        result
    )
    clone = shutil.copytree(root, tmp_path / "different")
    again = proofnode.run(clone, "node")
    assert [r["id"] for r in tests] == [r["id"] for r in again["tests"]]


@native
@pytest.mark.parametrize(
    "source", ["void 1;", "bad syntax", 'throw Error("sensitive-fixture")']
)
def test_file_without_tests_is_never_green(tmp_path, source):
    (tmp_path / "empty.test.js").write_text(source)
    with pytest.raises(RuntimeError) as exc:
        proofnode.run(tmp_path, "node")
    assert "sensitive-fixture" not in str(exc.value)


@native
def test_timeout(tmp_path):
    (tmp_path / "wait.test.js").write_text("setInterval(()=>{},1000)")
    with pytest.raises(RuntimeError, match="초"):
        proofnode.run(tmp_path, "node", timeout=0.25)


def _sample(kind):
    return {
        "numTotalTests": 3,
        "numPassedTests": 1,
        "numFailedTests": 1,
        "numPendingTests": 1,
        "success": False,
        "testResults": [
            {
                "name": "src/demo.test.ts",
                "status": "failed",
                "assertionResults": [
                    {"fullName": "one", "duration": 1, "status": "passed"},
                    {
                        "fullName": "two",
                        "status": "skipped" if kind == "vitest" else "pending",
                    },
                    {
                        "fullName": "three",
                        "status": "failed",
                        "duration": 1.5,
                        "failureMessages": [
                            "AssertionError: expected private-value in /Users/person/file"
                        ],
                    },
                ],
            }
        ],
    }


@pytest.mark.parametrize("kind", ["vitest", "jest"])
def test_json_adapter_validation_and_redaction(tmp_path, kind):
    raw = _sample(kind)
    tests = proofnode._parse(tmp_path, kind, json.dumps(raw), 1)
    assert all(t["file"] == "src/demo.test.ts" for t in tests)
    assert sorted(t["status"] for t in tests) == ["failed", "passed", "skipped"]
    assert "private-value" not in str(tests) and "person" not in str(tests)
    with pytest.raises(ValueError):
        proofnode._parse(tmp_path, kind, json.dumps(raw), 0)
    for patch in [
        {"numPassedTests": 9},
        {"numFailedTests": 0},
        {"success": True},
        {"wasInterrupted": True},
    ]:
        with pytest.raises((ValueError, RuntimeError)):
            proofnode._parse(tmp_path, kind, json.dumps({**raw, **patch}), 1)
    raw["testResults"][0]["name"] = "../outside.js"
    with pytest.raises(ValueError):
        proofnode._parse(tmp_path, kind, json.dumps(raw), 1)


@native
def test_malformed_report_is_actionable(tmp_path):
    fake = tmp_path / "node_modules/vitest/vitest.mjs"
    fake.parent.mkdir(parents=True)
    fake.write_text("""import fs from 'node:fs';
    const flag=process.argv.find(arg=>arg.startsWith('--outputFile='));
    fs.writeFileSync(flag.slice(13),'{"sensitive-fixture"');
    """)
    with pytest.raises(RuntimeError, match="불완전") as exc:
        proofnode.run(tmp_path, "vitest")
    assert "sensitive-fixture" not in str(exc.value)


@pytest.mark.parametrize(
    "title",
    [
        "case PRIVATE_TOKEN=sample-secret",
        "case other/sample-secret",
        "계정 sample-secret@example.org",
        "case password: sample-secret",
        "case C:\\sample-secret\\target",
        "case \u202e",
    ],
)
def test_label_redaction(title):
    text = proofnode._label(title, 200)
    assert "sample-secret" not in text and "\u202e" not in text


@pytest.mark.parametrize(
    ("message", "hint"),
    [
        ("AssertionError: expected 12 to equal 42", "단언 실패"),
        ("AssertionError: expected timeout but got success", "단언 실패"),
        ("TypeError: cannot read property timeout of null", "TypeError"),
        ("ReferenceError: unknown", "ReferenceError"),
        ("Error: test timed out after 3000ms", "제한 시간"),
        ("Error: STACK_TRACE_ERROR", "프로젝트에서 같은 테스트"),
    ],
)
def test_vitest_runner_stack_does_not_override_test_error(tmp_path, message, hint):
    raw = _sample("vitest")
    raw["testResults"][0]["assertionResults"][2]["failureMessages"] = [
        f"{message}\n    at /private/session/source.ts:1:2\n    at runWithTimeout (vitest/runner.js:1:2)"
    ]
    rows = proofnode._parse(tmp_path, "vitest", json.dumps(raw), 1)
    result = next(row for row in rows if row["status"] == "failed")
    assert hint in result["message"]
    assert "/private/session" not in result["message"]
