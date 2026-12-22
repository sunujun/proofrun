import json
import subprocess
import sys
from pathlib import Path

import pytest

from perf_lab import MAX_BYTES, MAX_ROWS, analyze

BASE = Path(__file__).resolve().parents[1]


def test_fold_fixture_matches_individual_source_rows():
    source = json.loads((BASE / "data/board.json").read_text())
    output = analyze((BASE / "examples/performance/fcp.csv").read_text())
    for key in ("before", "after"):
        data = next(case for case in source[key] if case["name"] == "large")
        assert output[key]["values"] == [x["fcpMs"] for x in data["samples"]]
        assert output[key]["median"] == data["median"]["fcpMs"]
    assert output["before"]["mean"] == 212
    assert output["after"]["mean"] == 92.8
    assert output["change"] == pytest.approx(-57.6923077)
    assert output["before"]["p95"] == 224
    assert output["paired"] and not output["warnings"] and output["verdict"] == "pass"


@pytest.mark.parametrize(
    ("new", "limit", "higher", "verdict"),
    [
        (105, 5, False, "pass"),
        (105, 4.999, False, "block"),
        (95, 5, True, "pass"),
        (93, 5, True, "block"),
        (91, 0, False, "pass"),
        (120, 0, True, "pass"),
        (100, 0, True, "pass"),
    ],
)
def test_budget_direction(new, limit, higher, verdict):
    result = analyze(json.dumps([[100] * 5, [new] * 5]), limit, higher)
    assert result["verdict"] == verdict
    assert result["change"] == new - 100


def test_nearest_rank_p95_even_median_and_outlier():
    out = analyze(
        json.dumps({"before": list(range(1, 21)), "after": [11] * 19 + [1000]})
    )
    assert out["before"]["p95"] == 19
    assert out["before"]["median"] == 10.5
    assert out["after"]["p95"] == 11
    assert out["after"]["mean"] == 60.45
    assert out["verdict"] == "pass"


def test_unpaired_and_insufficient_require_review():
    raw = "version,durationMs\n" + "before,2\nafter,1\n" * 5
    result = analyze(raw)
    assert result["verdict"] == "review" and result["warnings"] and not result["paired"]
    assert result["change"] == -50
    few = analyze("before,after\n1,4\n")
    assert few["verdict"] == "review" and few["paired"]
    uneven = analyze(json.dumps([[1] * 5, [2] * 7]))
    assert uneven["after"]["n"] == 7 and not uneven["paired"]
    zero = analyze(json.dumps([[0] * 5, [3] * 5]))
    assert zero["verdict"] == "review" and zero["change"] is None
    assert zero["meanChange"] is None and zero["p95Change"] is None


def test_bom_and_long_form_pair_order():
    data = "\ufeffrun,pair,version,sumActualDurationMs,commits\r\n"
    data += "".join(f"r{n},1,before,{n},3\n" for n in range(1, 6))
    data += "".join(f"r{n},1,after,{n / 2},4\n" for n in range(5, 0, -1))
    analysis = analyze(data)
    assert analysis["paired"] and analysis["change"] == -50
    assert analysis["after"]["values"] == [0.5, 1, 1.5, 2, 2.5]
    more = analyze(data + "r6,1,before,1,1")
    assert (
        more["before"]["n"] == 6 and not more["paired"] and more["verdict"] == "review"
    )


def test_actual_duration_multiple_updates_per_event():
    data = []
    for v, x in [("A", 2), ("B", 1)]:
        for event in range(5):
            for elapsed, phase, dur in [
                (0, "mount", 500),
                (1, "update", 3 * x),
                (2, "nested-update", x),
            ]:
                data.append(
                    {
                        "version": v,
                        "eventId": event,
                        "commitTime": event * 100 + elapsed,
                        "actualDuration": dur,
                        "phase": phase,
                        "profilerId": "private input",
                    }
                )
    a = analyze(json.dumps(data))
    assert a["before"]["values"] == [8] * 5 and a["after"]["values"] == [4] * 5
    assert a["excludedMounts"] == 10 and a["verdict"] == "pass"
    assert "private input" not in json.dumps(a)
    data[2]["profilerId"] = "another"
    with pytest.raises(ValueError, match="Profiler"):
        analyze(json.dumps(data))


def test_bad_values_fail_closed():
    for bad in [
        "",
        "x",
        "1",
        '["x"]',
        "[[1],[true]]",
        "{}",
        "[[],[]]",
        "[[NaN],[0]]",
        "[[Infinity],[1]]",
        '[{"version":"A","pair":NaN,"value":1},{"version":"B","pair":NaN,"value":2}]',
        "[[2],[-1]]",
        "before,after\n12ms,1\n",
        "before,after\n1,2,3\n",
        'before,after\n"unterminated,2',
        "before,after\n,3\n",
        "before,after,after\n1,3,4\n",
        "version,durationMs\nbefore,3\n",
        '{"before":[1],"before":[2],"after":[3]}',
        "pair,version,value\n1,before,2\n1,before,2\n1,after,1",
        "pair,version,actualDuration,commitTime\n1,A,1,10\n1,A,1,10\n1,B,1,20",
        "version,actualDuration,phase\nA,1,mount\nB,1,mount",
        "version,actualDuration,phase\nA,1,unknown\nB,2,update",
        "before,after\n" + "1,2\n" * (MAX_ROWS + 1),
        " " * MAX_BYTES + "x",
    ]:
        with pytest.raises(ValueError):
            analyze(bad)
    for budget in [float("inf"), float("nan"), -1, True, [], None]:
        with pytest.raises(ValueError):
            analyze("before,after\n1,1", budget)
    with pytest.raises(ValueError):
        analyze("before,after\n1,1", 5, "false")


def test_command_exit_and_json(tmp_path):
    path = tmp_path / "series.csv"
    for raw, exit_code in [
        ("before,after\n" + "4,6\n" * 5, 1),
        ("before,after\n1,1\n", 3),
        ("invalid", 2),
        ("before,after\n" + "4,3\n" * 5, 0),
    ]:
        path.write_text(raw)
        result = subprocess.run(
            [sys.executable, str(BASE / "perf_lab.py"), str(path), "--budget", "5"],
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode == exit_code
        if exit_code != 2:
            assert json.loads(result.stdout)["method"] == "median"
