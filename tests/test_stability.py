from copy import deepcopy
from unittest.mock import Mock

import pytest

from stability import repeat_run, summarize


def check(name, status="passed", duration=10, message=""):
    return {"id": name, "status": status, "durationMs": duration, "message": message}


def report(duration, *tests):
    return {"durationMs": duration, "tests": list(tests)}


def test_single_run_preserves_rows_without_traces():
    run = report(31, check("a"), check("b", "skipped"), check("c", "failed"))
    result = summarize([run])
    assert result == {**run, "unstable": 0, "times": [31]}
    assert result["tests"][0] is not run["tests"][0]


def test_mixed_results_keep_first_failure_and_median_without_mutating_runs():
    runs = [
        report(1000, check("x", "skipped", 900), check("y")),
        report(60, check("y"), check("x", "failed", 11, "first failure")),
        report(83, check("x", "passed", 2), check("y")),
        report(37, check("y"), check("x", "failed", 10, "another error")),
    ]
    original = deepcopy(runs)
    result = summarize(runs)
    assert runs == original
    assert result["times"] == [1000, 60, 83, 37]
    assert result["durationMs"] == 72
    assert result["unstable"] == 1
    x, y = result["tests"]
    assert x == {
        **check("x", "failed", 10.5, "first failure"),
        "trace": ["skipped", "failed", "passed", "failed"],
        "unstable": True,
    }
    assert y == {**check("y"), "trace": ["passed"] * 4, "unstable": False}


def test_new_and_disappearing_tests_keep_alignment_and_ignore_absent_durations():
    result = summarize(
        [
            report(90, check("gone", duration=24), check("sometimes", "failed")),
            report(44, check("new", duration=11)),
            report(73, check("new", duration=17), check("sometimes", "passed")),
        ]
    )
    rows = {row["id"]: row for row in result["tests"]}
    assert result["unstable"] == 3
    assert set(rows) == {"gone", "new", "sometimes"}
    assert rows["gone"]["trace"] == ["passed", "missing", "missing"]
    assert rows["gone"]["status"] == "skipped"
    assert rows["gone"]["durationMs"] == 24
    assert rows["new"]["trace"] == ["missing", "passed", "passed"]
    assert rows["new"]["status"] == "skipped"
    assert rows["new"]["durationMs"] == 14
    assert rows["sometimes"]["trace"] == ["failed", "missing", "passed"]
    assert rows["sometimes"]["status"] == "failed"


def test_pass_skip_transition_is_unstable_but_repeated_skips_and_failures_are_not():
    runs = [
        report(30, check("a"), check("b", "skipped"), check("c", "failed")),
        report(52, check("a", "skipped"), check("b", "skipped"), check("c", "failed")),
    ]
    result = summarize(runs)
    assert result["unstable"] == 1
    assert [(r["status"], r["unstable"]) for r in result["tests"]] == [
        ("skipped", True),
        ("skipped", False),
        ("failed", False),
    ]


def test_duplicate_id_in_one_round_is_rejected():
    with pytest.raises(RuntimeError, match="중복"):
        summarize(
            [report(15, check("a")), report(35, check("a"), check("a", "failed"))]
        )


@pytest.mark.parametrize("attempts", [-1, 0, 6])
def test_invalid_repeat_count_never_invokes_runner(tmp_path, attempts):
    execute, progress = Mock(), Mock()
    with pytest.raises(ValueError):
        repeat_run(tmp_path, tmp_path, "pytest", attempts, execute, progress)
    execute.assert_not_called()
    progress.assert_not_called()


def test_single_attempt_uses_prepared_snapshot(tmp_path):
    prepared, source = tmp_path / "copy", tmp_path / "original"
    execute = Mock(return_value=report(1, check("a")))
    assert repeat_run(prepared, source, "node", 1, execute, Mock()) == [
        execute.return_value
    ]
    execute.assert_called_once_with(prepared, "node", source)


def test_every_repeat_gets_a_clean_copy_and_reports_ordered_progress(tmp_path):
    prepared = tmp_path / "snapshot"
    prepared.mkdir()
    (prepared / "input").write_text("initial")
    source = tmp_path / "source"
    roots, progress = [], []

    def execute(root, engine, original):
        assert (engine, original) == ("pytest", source)
        assert root != prepared
        assert (root / "input").read_text() == "initial"
        (root / "input").write_text("mutated")
        roots.append(root)
        return report(len(roots), check("same"))

    runs = repeat_run(prepared, source, "pytest", 5, execute, progress.append)
    assert [r["durationMs"] for r in runs] == [1, 2, 3, 4, 5]
    assert len(set(roots)) == 5
    assert not any(root.exists() for root in roots)
    assert (prepared / "input").read_text() == "initial"
    assert [s.split()[-1] for s in progress] == [f"{i}/5" for i in range(1, 6)]


def test_runner_error_cleans_up_and_aborts_remaining_attempts(tmp_path):
    roots = []

    def fail(root, *_):
        roots.append(root)
        raise RuntimeError("runner failed")

    with pytest.raises(RuntimeError, match="runner failed"):
        repeat_run(tmp_path, tmp_path, "node", 3, fail, Mock())
    assert len(roots) == 1 and not roots[0].exists()
