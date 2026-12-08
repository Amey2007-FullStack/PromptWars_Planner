from datetime import date

import pytest

import config
from scheduler import advisor
from scheduler.disruption import (
    assess_impact,
    replan,
    replan_all_rules,
    split_baseline,
    validate_breakdown,
)
from scheduler.engine import build_schedule, deadlines_for
from scheduler.models import Breakdown, Job, Machine, Operation, ProblemData, Schedule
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


def _d1_setup() -> tuple[ProblemData, dict[str, float], Schedule]:
    problem = _make_problem(
        [
            ("J1", 2, [("Cutting", 2.0), ("Welding", 3.0)]),
            ("J2", 2, [("Cutting", 1.0), ("Welding", 2.0)]),
            ("J3", 2, [("Cutting", 3.0), ("Welding", 1.0)]),
        ],
        [("CUT-1", "Cutting"), ("WELD-1", "Welding")],
    )
    deadlines = {"J1": 6.0, "J2": 5.0, "J3": 12.0}
    baseline = build_schedule(problem, "EDD", deadlines)
    return problem, deadlines, baseline


def test_scenario_d1_hand_verified() -> None:
    problem, deadlines, baseline = _d1_setup()
    bd = Breakdown("WELD-1", start_h=3.0, duration_h=2.0)

    frozen, replanned_base, lost = split_baseline(baseline, bd)
    assert [(o.job_id, o.op_seq) for o in frozen] == [("J2", 1), ("J1", 1), ("J2", 2)]
    assert lost == 0.0
    assert len(replanned_base) == 3

    revised = replan(problem, baseline, bd, deadlines)
    assert [
        (o.job_id, o.op_seq, o.machine_id, o.start_h, o.end_h)
        for o in revised.operations
    ] == [
        ("J2", 1, "CUT-1", 0.0, 1.0),
        ("J1", 1, "CUT-1", 1.0, 3.0),
        ("J2", 2, "WELD-1", 1.0, 3.0),
        ("J3", 1, "CUT-1", 3.0, 6.0),
        ("J1", 2, "WELD-1", 5.0, 8.0),
        ("J3", 2, "WELD-1", 8.0, 9.0),
    ]

    impact = assess_impact(problem, baseline, revised, deadlines, bd)
    assert impact.lost_work_h == 0.0
    assert impact.replanned_op_count == 3
    jc = {c.job_id: c for c in impact.job_changes}
    assert (jc["J1"].baseline_finish_h, jc["J1"].revised_finish_h, jc["J1"].delay_h) == (6.0, 8.0, 2.0)
    assert (jc["J2"].baseline_finish_h, jc["J2"].revised_finish_h, jc["J2"].delay_h) == (3.0, 3.0, 0.0)
    assert (jc["J3"].baseline_finish_h, jc["J3"].revised_finish_h, jc["J3"].delay_h) == (7.0, 9.0, 2.0)
    assert (jc["J1"].baseline_status, jc["J1"].revised_status) == (config.STATUS_AT_RISK, config.STATUS_LATE)
    assert (jc["J2"].baseline_status, jc["J2"].revised_status) == (config.STATUS_AT_RISK, config.STATUS_AT_RISK)
    assert (jc["J3"].baseline_status, jc["J3"].revised_status) == (config.STATUS_ON_TIME, config.STATUS_AT_RISK)
    assert impact.delayed_jobs == ("J1", "J3")
    assert impact.newly_late == ("J1",)
    assert impact.no_longer_late == ()
    assert impact.before.on_time_pct == 100.0
    assert impact.after.on_time_pct == 66.7
    assert impact.before.total_tardiness_h == 0.0
    assert impact.after.total_tardiness_h == 2.0
    assert impact.before.makespan_h == 7.0
    assert impact.after.makespan_h == 9.0


def test_scenario_d2_interrupted_operation_restarts() -> None:
    problem = _make_problem(
        [("J1", 2, [("Welding", 4.0)]), ("J2", 2, [("Welding", 3.0)])],
        [("WELD-1", "Welding")],
    )
    deadlines = {"J1": 10.0, "J2": 12.0}
    baseline = build_schedule(problem, "EDD", deadlines)
    bd = Breakdown("WELD-1", start_h=2.0, duration_h=3.0)

    frozen, replanned_base, lost = split_baseline(baseline, bd)
    assert frozen == ()
    assert len(replanned_base) == 2
    assert lost == 2.0

    revised = replan(problem, baseline, bd, deadlines)
    assert [(o.job_id, o.start_h, o.end_h) for o in revised.operations] == [
        ("J1", 5.0, 9.0),
        ("J2", 9.0, 12.0),
    ]
    impact = assess_impact(problem, baseline, revised, deadlines, bd)
    jc = {c.job_id: c for c in impact.job_changes}
    assert (jc["J1"].baseline_status, jc["J1"].revised_status) == (config.STATUS_ON_TIME, config.STATUS_AT_RISK)
    assert (jc["J2"].baseline_status, jc["J2"].revised_status) == (config.STATUS_ON_TIME, config.STATUS_AT_RISK)
    assert (jc["J1"].delay_h, jc["J2"].delay_h) == (5.0, 5.0)
    assert impact.newly_late == ()
    assert impact.before.makespan_h == 7.0
    assert impact.after.makespan_h == 12.0


def test_scenario_d3_breakdown_after_all_work_done() -> None:
    problem, deadlines, baseline = _d1_setup()
    bd = Breakdown("WELD-1", start_h=7.0, duration_h=3.0)
    revised = replan(problem, baseline, bd, deadlines)
    assert revised.operations == baseline.operations
    impact = assess_impact(problem, baseline, revised, deadlines, bd)
    assert impact.replanned_op_count == 0
    assert impact.delayed_jobs == ()
    assert impact.newly_late == ()
    assert impact.lost_work_h == 0.0


def test_scenario_d4_breakdown_at_time_zero() -> None:
    problem, deadlines, baseline = _d1_setup()
    bd = Breakdown("WELD-1", start_h=0.0, duration_h=2.0)
    frozen, _, _ = split_baseline(baseline, bd)
    assert frozen == ()

    revised = replan(problem, baseline, bd, deadlines)
    assert [
        (o.job_id, o.op_seq, o.machine_id, o.start_h, o.end_h)
        for o in revised.operations
    ] == [
        ("J2", 1, "CUT-1", 0.0, 1.0),
        ("J1", 1, "CUT-1", 1.0, 3.0),
        ("J2", 2, "WELD-1", 2.0, 4.0),
        ("J3", 1, "CUT-1", 3.0, 6.0),
        ("J1", 2, "WELD-1", 4.0, 7.0),
        ("J3", 2, "WELD-1", 7.0, 8.0),
    ]
    assert revised.makespan_h == 8.0
    impact = assess_impact(problem, baseline, revised, deadlines, bd)
    jc = {c.job_id: c for c in impact.job_changes}
    assert jc["J1"].revised_finish_h == 7.0 and jc["J1"].revised_status == config.STATUS_LATE
    assert jc["J2"].revised_finish_h == 4.0
    assert jc["J3"].revised_finish_h == 8.0


def test_scenario_d5_parallel_machines_job_moves() -> None:
    problem = _make_problem(
        [
            ("J1", 2, [("Cutting", 4.0)]),
            ("J2", 2, [("Cutting", 4.0)]),
            ("J3", 2, [("Cutting", 4.0)]),
        ],
        [("CUT-1", "Cutting"), ("CUT-2", "Cutting")],
    )
    deadlines = {"J1": 4.0, "J2": 4.0, "J3": 10.0}
    baseline = build_schedule(problem, "EDD", deadlines)
    bd = Breakdown("CUT-1", start_h=2.0, duration_h=4.0)

    frozen, replanned_base, lost = split_baseline(baseline, bd)
    assert [(o.job_id, o.machine_id, o.start_h, o.end_h) for o in frozen] == [
        ("J2", "CUT-2", 0.0, 4.0)
    ]
    assert [o.job_id for o in replanned_base] == ["J1", "J3"]
    assert lost == 2.0

    revised = replan(problem, baseline, bd, deadlines)
    assert [(o.job_id, o.machine_id, o.start_h, o.end_h) for o in revised.operations] == [
        ("J2", "CUT-2", 0.0, 4.0),
        ("J1", "CUT-2", 4.0, 8.0),
        ("J3", "CUT-1", 6.0, 10.0),
    ]
    impact = assess_impact(problem, baseline, revised, deadlines, bd)
    jc = {c.job_id: c for c in impact.job_changes}
    assert (jc["J1"].baseline_status, jc["J1"].revised_status) == (config.STATUS_AT_RISK, config.STATUS_LATE)
    assert (jc["J3"].baseline_status, jc["J3"].revised_status) == (config.STATUS_AT_RISK, config.STATUS_AT_RISK)
    assert impact.newly_late == ("J1",)


def test_split_baseline_boundaries() -> None:
    _, _, baseline = _d1_setup()
    frozen, replanned, _ = split_baseline(baseline, Breakdown("WELD-1", start_h=3.0, duration_h=2.0))
    assert ("J2", 2) in {(o.job_id, o.op_seq) for o in frozen}
    assert ("J1", 2) in {(o.job_id, o.op_seq) for o in replanned}


def test_disruption_validation_errors() -> None:
    problem, deadlines, baseline = _d1_setup()

    with pytest.raises(ValueError):
        validate_breakdown(problem, Breakdown("NOPE", 1.0, 2.0))
    with pytest.raises(ValueError):
        validate_breakdown(problem, Breakdown("WELD-1", -1.0, 2.0))
    with pytest.raises(ValueError):
        validate_breakdown(problem, Breakdown("WELD-1", 1.0, 0.0))
    with pytest.raises(ValueError):
        validate_breakdown(problem, Breakdown("WELD-1", 1.0, -2.0))
    with pytest.raises(ValueError):
        validate_breakdown(problem, Breakdown("WELD-1", float("nan"), 2.0))
    with pytest.raises(ValueError):
        validate_breakdown(problem, Breakdown("WELD-1", 1.0, float("inf")))

    bd = Breakdown("WELD-1", 3.0, 2.0)
    bad_missing = Schedule("EDD", baseline.operations[:-1])
    with pytest.raises(ValueError):
        replan(problem, bad_missing, bd, deadlines)

    bad_dup = Schedule("EDD", (*baseline.operations, baseline.operations[0]))
    with pytest.raises(ValueError):
        replan(problem, bad_dup, bd, deadlines)

    with pytest.raises(ValueError):
        replan(problem, baseline, bd, {"J1": 6.0})


def test_replan_all_rules_on_d1() -> None:
    problem, deadlines, baseline = _d1_setup()
    bd = Breakdown("WELD-1", start_h=3.0, duration_h=2.0)
    results = replan_all_rules(problem, baseline, bd, deadlines)

    assert tuple(r.rule_name for r in results) == config.RULE_NAMES
    assert all(len(r.schedule.operations) == 6 for r in results)
    assert results[0].schedule == replan(problem, baseline, bd, deadlines, rule_name="EDD")

    rec = advisor.recommend(results)
    best_key = min(
        (r.metrics.late_count, r.metrics.total_tardiness_h, r.metrics.makespan_h)
        for r in results
    )
    best_metrics = next(r.metrics for r in results if r.rule_name == rec.best_rule)
    assert (best_metrics.late_count, best_metrics.total_tardiness_h, best_metrics.makespan_h) == best_key


def test_disruption_invariants_on_sample_data() -> None:
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    deadlines = deadlines_for(problem, date.fromisoformat(config.SAMPLE_PLAN_START))
    eps = config.EPSILON

    for rule in config.RULE_NAMES:
        baseline = build_schedule(problem, rule, deadlines)
        for machine in problem.machines:
            for start_h, dur_h in ((3.0, 4.0), (10.0, 8.0), (20.0, 2.0)):
                bd = Breakdown(machine.machine_id, start_h, dur_h)
                rev1 = replan(problem, baseline, bd, deadlines)
                rev2 = replan(problem, baseline, bd, deadlines)
                assert rev1 == rev2

                assert len(rev1.operations) == 44
                assert len({(o.job_id, o.op_seq) for o in rev1.operations}) == 44

                by_machine: dict[str, list] = {}
                by_job: dict[str, list] = {}
                for op in rev1.operations:
                    by_machine.setdefault(op.machine_id, []).append(op)
                    by_job.setdefault(op.job_id, []).append(op)

                for m_ops in by_machine.values():
                    ordered = sorted(m_ops, key=lambda o: o.start_h)
                    for a, b in zip(ordered, ordered[1:]):
                        assert a.end_h <= b.start_h + eps

                for j_ops in by_job.values():
                    ordered = sorted(j_ops, key=lambda o: o.op_seq)
                    assert [o.op_seq for o in ordered] == list(range(1, len(ordered) + 1))
                    for a, b in zip(ordered, ordered[1:]):
                        assert a.end_h <= b.start_h + eps

                frozen, replanned_base, _ = split_baseline(baseline, bd)
                rev_set = set(rev1.operations)
                for fop in frozen:
                    assert fop in rev_set

                replanned_keys = {(o.job_id, o.op_seq) for o in replanned_base}
                for op in rev1.operations:
                    if (op.job_id, op.op_seq) in replanned_keys:
                        assert op.start_h >= start_h - eps

                for op in by_machine.get(machine.machine_id, []):
                    assert op.end_h <= bd.start_h + eps or op.start_h >= bd.end_h - eps

                impact = assess_impact(problem, baseline, rev1, deadlines, bd)
                jc_map = {c.job_id: c for c in impact.job_changes}
                assert all(jc_map[jid].delay_h > 0 for jid in impact.delayed_jobs)
