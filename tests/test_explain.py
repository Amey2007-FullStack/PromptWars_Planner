from datetime import date

import pytest

import config
from scheduler import metrics
from scheduler.disruption import assess_impact, replan
from scheduler.engine import build_schedule, deadlines_for
from scheduler.explain import explain_impact, explain_jobs, plan_headline
from scheduler.models import Breakdown, Job, Machine, Operation, ProblemData
from utils.io import build_problem_data, load_sample_frames
from utils.validation import validate_all


def _make_problem(
    jobs_spec: list[tuple[str, list[tuple[str, float]]]],
    machines_spec: list[tuple[str, str]],
) -> ProblemData:
    dummy_due = date(2026, 12, 15)
    jobs = tuple(Job(jid, "Acme", "Widget", 2, dummy_due) for jid, _ in jobs_spec)
    ops = tuple(
        Operation(jid, seq, mtype, dur)
        for jid, op_list in jobs_spec
        for seq, (mtype, dur) in enumerate(op_list, start=1)
    )
    machines = tuple(Machine(mid, mtype) for mid, mtype in machines_spec)
    return ProblemData(jobs=jobs, operations=ops, machines=machines)


def _case_a() -> tuple[ProblemData, dict[str, float]]:
    problem = _make_problem(
        [
            ("J1", [("Cutting", 2.0), ("Welding", 3.0)]),
            ("J2", [("Cutting", 1.0), ("Welding", 2.0)]),
            ("J3", [("Cutting", 3.0), ("Welding", 1.0)]),
        ],
        [("CUT-1", "Cutting"), ("WELD-1", "Welding")],
    )
    return problem, {"J1": 6.0, "J2": 5.0, "J3": 12.0}


def test_explain_case_a() -> None:
    problem, deadlines = _case_a()
    sched = build_schedule(problem, "EDD", deadlines)
    summary = metrics.summarize(problem, sched, deadlines)

    assert plan_headline(summary) == (
        "3 of 3 jobs finish on time (100.0%); 0 late, 2 at risk. "
        "Total lateness 0.0h; the plan finishes at working hour 7.0. "
        "Cutting is the bottleneck."
    )

    exps = explain_jobs(problem, sched, deadlines)
    assert [e.job_id for e in exps] == ["J1", "J2"]
    assert exps[0].status == "At risk"
    assert exps[0].headline == (
        "J1 (Acme, Widget) meets its deadline with only 0.0h to spare "
        "(finishes at hour 6.0, due by hour 6.0)."
    )
    assert exps[0].details == (
        "It spent 1.0h waiting for machines; the longest wait was 1.0h before operation 1 (Cutting).",
        "Cutting is this plan's bottleneck: its machines were busy 86% of the time and jobs waited 4.0h in total for them.",
    )
    assert exps[1].status == "At risk"
    assert exps[1].headline == (
        "J2 (Acme, Widget) meets its deadline with only 2.0h to spare "
        "(finishes at hour 3.0, due by hour 5.0)."
    )
    assert exps[1].details == (
        "It never waited for a machine; its slack is small because its processing time almost fills the time available.",
    )

    all_exps = explain_jobs(problem, sched, deadlines, include_on_time=True)
    assert [e.job_id for e in all_exps] == ["J1", "J2", "J3"]
    assert all_exps[2].details == ()
    assert all_exps[2].headline == (
        "J3 (Acme, Widget) is on schedule: it finishes at working hour 7.0, "
        "5.0h before its deadline."
    )


def test_explain_case_b() -> None:
    problem = _make_problem(
        [("J1", [("Cutting", 3.0)]), ("J2", [("Cutting", 2.0)])],
        [("M1", "Cutting")],
    )
    deadlines = {"J1": 3.0, "J2": 4.0}
    sched = build_schedule(problem, "EDD", deadlines)
    summary = metrics.summarize(problem, sched, deadlines)

    assert plan_headline(summary) == (
        "1 of 2 jobs finish on time (50.0%); 1 late, 1 at risk. "
        "Total lateness 1.0h; the plan finishes at working hour 5.0. "
        "Cutting is the bottleneck."
    )

    exps = explain_jobs(problem, sched, deadlines)
    assert [e.job_id for e in exps] == ["J2", "J1"]
    assert exps[0].headline == (
        "J2 (Acme, Widget) is late by 1.0h: it finishes at working hour 5.0 "
        "but was due by hour 4.0."
    )
    assert exps[0].details == (
        "It spent 3.0h waiting for machines; the longest wait was 3.0h before operation 1 (Cutting).",
        "Cutting is this plan's bottleneck: its machines were busy 100% of the time and jobs waited 3.0h in total for them.",
        "Adding capacity on Cutting or moving other work off it would help most.",
    )
    assert exps[1].headline == (
        "J1 (Acme, Widget) meets its deadline with only 0.0h to spare "
        "(finishes at hour 3.0, due by hour 3.0)."
    )
    assert exps[1].details == (
        "It never waited for a machine; its slack is small because its processing time almost fills the time available.",
    )


def test_explain_infeasible_and_overdue() -> None:
    problem = _make_problem([("J1", [("Cutting", 10.0)])], [("M1", "Cutting")])

    sched_inf = build_schedule(problem, "EDD", {"J1": 6.0})
    sum_inf = metrics.summarize(problem, sched_inf, {"J1": 6.0})
    assert "bottleneck" not in plan_headline(sum_inf).lower()
    exp_inf = explain_jobs(problem, sched_inf, {"J1": 6.0})
    assert exp_inf[0].details == (
        "Even with no waiting it could not finish in time: it needs 10.0h of "
        "processing and its deadline is at hour 6.0.",
    )

    sched_ov = build_schedule(problem, "EDD", {"J1": -8.0})
    exp_ov = explain_jobs(problem, sched_ov, {"J1": -8.0})
    assert exp_ov[0].details[0] == (
        "This job was already overdue when the plan starts (deadline at working hour -8.0)."
    )
    assert len(exp_ov[0].details) == 1


def test_explain_impact_d1_and_max_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    problem, deadlines = _case_a()
    baseline = build_schedule(problem, "EDD", deadlines)
    bd = Breakdown("WELD-1", start_h=3.0, duration_h=2.0)
    revised = replan(problem, baseline, bd, deadlines)
    impact = assess_impact(problem, baseline, revised, deadlines, bd)

    exp = explain_impact(impact)
    assert exp.summary == (
        "WELD-1 is down from working hour 3.0 to 5.0 (2.0h). "
        "3 operation(s) were re-planned."
    )
    assert exp.lines == (
        "2 job(s) are delayed; the largest delay is J1 (+2.0h).",
        "Newly late: J1.",
        "On-time jobs went from 100.0% to 66.7%; total lateness from 0.0h to 2.0h; the plan now finishes at working hour 9.0 instead of 7.0.",
        "J1: +2.0h, finishes at hour 8.0 instead of 6.0 (status: At risk to Late).",
        "J3: +2.0h, finishes at hour 9.0 instead of 7.0 (status: On time to At risk).",
    )

    monkeypatch.setattr(config, "MAX_LISTED_JOBS", 1)
    capped = explain_impact(impact)
    assert capped.lines[-2:] == (
        "J1: +2.0h, finishes at hour 8.0 instead of 6.0 (status: At risk to Late).",
        "and 1 more delayed job(s).",
    )


def test_explain_impact_d2_and_d3() -> None:
    p2 = _make_problem(
        [("J1", [("Welding", 4.0)]), ("J2", [("Welding", 3.0)])],
        [("WELD-1", "Welding")],
    )
    d2 = {"J1": 10.0, "J2": 12.0}
    b2 = build_schedule(p2, "EDD", d2)
    bd2 = Breakdown("WELD-1", start_h=2.0, duration_h=3.0)
    r2 = replan(p2, b2, bd2, d2)
    exp2 = explain_impact(assess_impact(p2, b2, r2, d2, bd2))
    assert exp2.summary == (
        "WELD-1 is down from working hour 2.0 to 5.0 (3.0h). "
        "2 operation(s) were re-planned. 2.0h of work in progress was lost."
    )
    assert exp2.lines == (
        "2 job(s) are delayed; the largest delay is J1 (+5.0h).",
        "On-time jobs went from 100.0% to 100.0%; total lateness from 0.0h to 0.0h; the plan now finishes at working hour 12.0 instead of 7.0.",
        "J1: +5.0h, finishes at hour 9.0 instead of 4.0 (status: On time to At risk).",
        "J2: +5.0h, finishes at hour 12.0 instead of 7.0 (status: On time to At risk).",
    )

    p1, d1 = _case_a()
    b1 = build_schedule(p1, "EDD", d1)
    bd3 = Breakdown("WELD-1", start_h=7.0, duration_h=3.0)
    r3 = replan(p1, b1, bd3, d1)
    exp3 = explain_impact(assess_impact(p1, b1, r3, d1, bd3))
    assert exp3.summary == (
        "WELD-1 is down from working hour 7.0 to 10.0 (3.0h), "
        "but no work was affected, so the plan is unchanged."
    )
    assert exp3.lines == ("No job is delayed by this breakdown.",)


def test_explain_invariants_on_sample_data() -> None:
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    deadlines = deadlines_for(problem, date.fromisoformat(config.SAMPLE_PLAN_START))

    for rule in config.RULE_NAMES:
        sched = build_schedule(problem, rule, deadlines)
        summary = metrics.summarize(problem, sched, deadlines)
        headline = plan_headline(summary)
        assert headline.endswith(".")
        assert str(summary.job_count) in headline

        exps1 = explain_jobs(problem, sched, deadlines)
        exps2 = explain_jobs(problem, sched, deadlines)
        assert exps1 == exps2
        assert len(exps1) == summary.late_count + summary.at_risk_count

        for e in exps1:
            assert e.headline.startswith(e.job_id)
            if e.status == config.STATUS_LATE:
                assert "is late by" in e.headline
                assert len(e.details) > 0
            elif e.status == config.STATUS_AT_RISK:
                assert "meets its deadline with only" in e.headline

        for bd in (Breakdown("WELD-1", 6.0, 8.0), Breakdown("CUT-1", 3.0, 4.0)):
            rev = replan(problem, sched, bd, deadlines)
            imp_exp = explain_impact(assess_impact(problem, sched, rev, deadlines, bd))
            assert len(imp_exp.summary) > 0
            assert len(imp_exp.lines) >= 1
            assert all(isinstance(line, str) for line in imp_exp.lines)
