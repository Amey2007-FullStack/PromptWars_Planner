from datetime import date

import pytest

import config
from scheduler.advisor import compare_rules, comparison_rows, recommend
from scheduler.engine import deadlines_for
from scheduler.models import Job, Machine, Operation, ProblemData
from utils.io import build_problem_data, load_sample_frames
from utils.validation import validate_all


def _make_problem(
    jobs_spec: list[tuple[str, int, list[tuple[str, float]]]],
    machines_spec: list[tuple[str, str]],
) -> ProblemData:
    dummy_due = date(2026, 12, 15)
    jobs = tuple(Job(jid, "Cust", "Prod", prio, dummy_due) for jid, prio, _ in jobs_spec)
    ops = tuple(
        Operation(jid, seq, mtype, dur)
        for jid, _, op_list in jobs_spec
        for seq, (mtype, dur) in enumerate(op_list, start=1)
    )
    machines = tuple(Machine(mid, mtype) for mid, mtype in machines_spec)
    return ProblemData(jobs=jobs, operations=ops, machines=machines)


def _case_b() -> tuple[ProblemData, dict[str, float]]:
    problem = _make_problem(
        [
            ("J1", 2, [("Cutting", 3.0)]),
            ("J2", 2, [("Cutting", 2.0)]),
        ],
        [("M1", "Cutting")],
    )
    return problem, {"J1": 3.0, "J2": 4.0}


def test_advisor_case_b_ranking_reason_and_rows() -> None:
    problem, deadlines = _case_b()
    results = compare_rules(problem, deadlines)
    rec = recommend(results)

    assert rec.ranking == ("EDD", "CR", "SMART", "SPT")
    assert rec.best_rule == "EDD"
    assert rec.reason == (
        "EDD is recommended: 1/2 jobs on time (50.0%) and 1.0h total lateness, "
        "versus 1/2 jobs on time (50.0%) and 2.0h total lateness for SPT. "
        "Closest alternative: CR (1/2 on time, 1.0h lateness)."
    )

    rows = comparison_rows(results, rec)
    assert [row["rule"] for row in rows] == ["EDD", "CR", "SMART", "SPT"]
    assert rows[0] == {
        "rule": "EDD",
        "jobs_on_time": 1,
        "jobs_late": 1,
        "on_time_pct": 50.0,
        "total_tardiness_h": 1.0,
        "makespan_h": 5.0,
        "avg_utilization_pct": 100.0,
        "recommended": True,
    }
    assert all(row["recommended"] is False for row in rows[1:])


def test_advisor_tie_case() -> None:
    problem = _make_problem([("J1", 1, [("Cutting", 2.0)])], [("M1", "Cutting")])
    results = compare_rules(problem, {"J1": 10.0})
    rec = recommend(results)
    assert rec.ranking == ("EDD", "SPT", "CR", "SMART")
    assert rec.reason == (
        "All rules give the same result on this data (0 late job(s), 0.0h total lateness), "
        "so EDD is shown first by default."
    )


def test_advisor_single_and_two_rules() -> None:
    problem, deadlines = _case_b()

    single_rec = recommend(compare_rules(problem, deadlines, rule_names=["CR"]))
    assert single_rec.reason == "Only one rule was evaluated."

    two_rec = recommend(compare_rules(problem, deadlines, rule_names=["SPT", "EDD"]))
    assert two_rec.ranking == ("EDD", "SPT")
    assert "Closest alternative" not in two_rec.reason


def test_advisor_error_cases() -> None:
    problem, deadlines = _case_b()
    with pytest.raises(ValueError):
        compare_rules(problem, deadlines, rule_names=["UNKNOWN"])
    with pytest.raises(ValueError):
        compare_rules(problem, deadlines, rule_names=[])
    with pytest.raises(ValueError):
        recommend([])


def test_advisor_on_sample_data() -> None:
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    deadlines = deadlines_for(problem, date.fromisoformat(config.SAMPLE_PLAN_START))

    results = compare_rules(problem, deadlines)
    assert len(results) == 4
    assert all(len(r.schedule.operations) == 44 for r in results)

    rec1 = recommend(results)
    rec2 = recommend(results)
    assert rec1 == rec2
    assert set(rec1.ranking) == set(config.RULE_NAMES)
    assert len(rec1.ranking) == 4
    assert isinstance(rec1.reason, str) and len(rec1.reason) > 0

    best_key = min(
        (r.metrics.late_count, r.metrics.total_tardiness_h, r.metrics.makespan_h)
        for r in results
    )
    by_name = {r.rule_name: r for r in results}
    best_metrics = by_name[rec1.best_rule].metrics
    assert (best_metrics.late_count, best_metrics.total_tardiness_h, best_metrics.makespan_h) == best_key
