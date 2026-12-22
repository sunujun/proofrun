"""Only fake reports, no external services or repository metadata."""

import json
import subprocess
import sys

import pytest

import handoff


@pytest.fixture
def report():
    return {
        "id": 42,
        "verdict": "block",
        "engine": "vitest",
        "ref": "worktree",
        "repeat": 2,
        "unstable": 1,
        "durationMs": 92,
        "baseline": 12,
        "delta": {"added": 1, "removed": 2, "regressed": 1, "fixed": 1},
        "source": {
            "git": True,
            "branch": "sensitive",
            "changes": [
                {"status": "modified", "path": "src/chat.ts"},
                {"status": "untracked", "path": "test/chat.test.ts"},
                {"status": "added", "path": "README.md"},
                {"status": "deleted", "path": ".env"},
            ],
        },
        "tests": [
            {
                "status": "failed",
                "name": "채팅 › 알림",
                "file": "test/chat.test.ts",
                "unstable": True,
                "trace": ["passed", "failed"],
                "message": "sensitive",
            },
            {"status": "passed", "name": "검색"},
            {"status": "skipped", "name": "열기"},
        ],
        "counts": {"total": 3, "passed": 1, "skipped": 1, "failed": 1},
        "advice": {"action": "sensitive"},
    }


def test_private_draft_includes_actual_measurements(report):
    text = handoff.render(report)
    assert text == handoff.render(report)
    for s in [
        "PR 검증 기록",
        "통과 1건",
        "실패 1건",
        "건너뜀 1건",
        "실행마다 결과가 달라진 검사 1건",
        "중앙값 92ms",
        "기준 실행 12번",
        "새 검사 1건",
        "발견되지 않은 검사 2건",
        "기준에서 통과했던 1건",
        "실패 → 통과 1건",
        "테스트 1개 (미추적 1)",
        "소스 코드 1개 (수정 1)",
        "문서 1개",
        "공유 전",
        "proofrun run . --repeat 2",
    ]:
        assert s in text
    for s in ("sensitive", "README.md", ".env", "chat", "채팅", "열기", "검색"):
        assert s not in text


def test_opt_in_agent(report):
    text = handoff.render(report, "agent", True)
    for s in (
        "코딩 에이전트",
        "재현 전",
        "재발 방지",
        "test/chat.test.ts",
        "src/chat.ts",
        "통과 → 실패 ·",
        "채팅 › 알림",
        "경로 생략",
    ):
        assert s in text
    assert ".env" not in text
    assert "sensitive" not in text


@pytest.mark.parametrize(
    "unsafe",
    [
        "/rand/sensitive",
        "../sensitive",
        r"C:\sensitive",
        "sensitive@example.org",
        "src/sensitive\n#",
        "sensitive\u202e",
        "sensitive\x60",
        "api_key-sensitive",
        "sk-sensitive",
        "secret/sensitive",
        "src/sensitive.pem",
        "sensitive<script>",
    ],
)
def test_untrusted_labels_are_never_interpreted(report, unsafe):
    report["tests"][0].update(name=unsafe, file=unsafe)
    report["source"]["changes"].append({"status": "modified", "path": unsafe})
    assert "sensitive" not in handoff.render(report, "agent", True)


def test_incomplete_run_does_not_report_zero_as_success(report):
    report.update(
        verdict="error",
        ref="HEAD",
        tests=[],
        error="sensitive",
        counts={"total": 0, "passed": 0, "failed": 0, "skipped": 0},
    )
    text = handoff.render(report, include_names=True)
    assert "실행 오류" in text and "proofrun run . --head --repeat 2" in text
    assert not any(
        s in text for s in ("통과 0", "sensitive", "chat", "새 검사", "기준 실행 ")
    )


def test_clean_run_no_git_no_baseline(report):
    report.update(
        verdict="pass",
        repeat=1,
        engine="unittest",
        unstable=0,
        delta=None,
        baseline=None,
        counts={"total": 1, "passed": 1, "failed": 0, "skipped": 0},
        tests=[{"status": "passed"}],
        source={"git": False},
    )
    text = handoff.render(report)
    assert "비교 데이터가 없어" in text and "Git 변경 목록이 없어" in text
    assert "실행 시간 92ms" in text and "--repeat" not in text
    report.update(
        verdict="review",
        baseline=23,
        delta={"added": 0, "removed": 4, "fixed": 0, "regressed": 0},
    )
    assert "기준에서만 발견된 4건" in handoff.render(report)


def test_malformed_data_and_nonboolean_opt_in_rejected(report):
    for obj in (
        None,
        [],
        {},
        dict(report, engine="sensitive"),
        dict(report, tests=[]),
        dict(report, verdict="pass"),
        dict(report, repeat=0),
        dict(report, durationMs="sensitive"),
        dict(report, counts={"total": 2}),
    ):
        with pytest.raises(ValueError, match="Proofrun") as exc:
            handoff.render(obj)
        assert "sensitive" not in str(exc.value)
    with pytest.raises(ValueError):
        handoff.render(report, include_names="false")
    with pytest.raises(ValueError):
        handoff.render(report, kind="send")


def test_standalone_via_stdin(report):
    cmd = [sys.executable, handoff.__file__, "--kind", "agent"]
    output = subprocess.run(
        cmd, text=True, capture_output=True, check=True, input=json.dumps(report)
    )
    assert output.stdout == handoff.render(report, "agent")
    bad = subprocess.run(
        cmd, check=False, text=True, capture_output=True, input="invalid-sensitive"
    )
    assert bad.returncode == 2 and not bad.stdout and "sensitive" not in bad.stderr


def test_handoff_keeps_skip_transitions_and_supports_old_reports(report):
    assert "그 밖의 건너뜀" not in handoff.render(report)
    report["delta"]["other"] = 2
    assert "그 밖의 건너뜀 관련 상태 변경 2건" in handoff.render(report)
