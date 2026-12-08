from datetime import date

import pytest

import config
from scheduler.engine import build_schedule, deadlines_for
from scheduler.metrics import (
    find_bottleneck,
    job_results,
    machine_loads,
    operation_waits,
    summarize,
    type_loads,
)
from scheduler.models import (
    Job,
    Machine,
    Operation,
    ProblemData,
    Schedule,
    ScheduledOperation,
)
from utils.io import build_problem_data, load_sample_frames
from utils.validation import validate_all


def _make_problem(
    jobs_spec: list[tuple[str, int, list[tuple[str, float]]]],
    machines_spec: list[tuple[str, str]],
) -> ProblemData:
    dummy_due = date(2026, 12, 15)
    jobs = tuple(Job(jid, f"Cust-{jid}", f"Prod-{jid}", prio, dummy_due) for jid, prio, _ in jobs_spec)
    ops = tuple(
        Operation(jid, seq, mtype, dur)
        for jid, _, op_list in jobs_spec
        for seq, (mtype, dur) in enumerate(op_list, start=1)
    )
    machines = tuple(Machine(mid, mtype) for mid, mtype in machines_spec)
    return ProblemData(jobs=jobs, operations=ops, machines=machines)


def _case_a() -> tuple[ProblemData, dict[str, float]]:
    problem = _make_problem(
        [
            ("J1", 1, [("Cutting", 2.0), ("Welding", 3.0)]),
            ("J2", 1, [("Cutting", 1.0), ("Welding", 2.0)]),
            ("J3", 1, [("Cutting", 3.0), ("Welding", 1.0)]),
        ],
        [("CUT-1", "Cutting"), ("WELD-1", "Welding")],
    )
    return problem, {"J1": 6.0, "J2": 5.0, "J3": 12.0}


def _case_b() -> tuple[ProblemData, dict[str, float]]:
    problem = _make_problem(
        [
            ("J1", 2, [("Cutting", 3.0)]),
            ("J2", 2, [("Cutting", 2.0)]),
        ],
        [("M1", "Cutting")],
    )
    return problem, {"J1": 3.0, "J2": 4.0}


def test_case_a_metrics_and_buffer(monkeypatch: pytest.MonkeyPatch) -> None:
    problem, deadlines = _case_a()
    sched = build_schedule(problem, "EDD", deadlines)

    jr = {r.job_id: r for r in job_results(problem, sched, deadlines)}
    assert [jr[k].finish_h for k in ("J1", "J2", "J3")] == [6.0, 3.0, 7.0]
    assert [jr[k].slack_h for k in ("J1", "J2", "J3")] == [0.0, 2.0, 5.0]
    assert all(jr[k].tardiness_h == 0.0 for k in ("J1", "J2", "J3"))
    assert [jr[k].status for k in ("J1", "J2", "J3")] == [
        config.STATUS_AT_RISK,
        config.STATUS_AT_RISK,
        config.STATUS_ON_TIME,
    ]

    waits = {(w.job_id, w.op_seq): w.wait_h for w in operation_waits(sched)}
    assert waits == {
        ("J1", 1): 1.0,
        ("J1", 2): 0.0,
        ("J2", 1): 0.0,
        ("J2", 2): 0.0,
        ("J3", 1): 3.0,
        ("J3", 2): 0.0,
    }

    ml = {m.machine_id: m for m in machine_loads(problem, sched)}
    assert ml["CUT-1"].busy_h == 6.0 and ml["CUT-1"].utilization == 0.8571
    assert ml["WELD-1"].busy_h == 6.0 and ml["WELD-1"].utilization == 0.8571

    tl = {t.machine_type: t for t in type_loads(problem, sched)}
    assert tl["Cutting"].machine_count == 1
    assert tl["Cutting"].busy_h == 6.0
    assert tl["Cutting"].total_wait_h == 4.0
    assert tl["Welding"].machine_count == 1
    assert tl["Welding"].busy_h == 6.0
    assert tl["Welding"].total_wait_h == 0.0
    assert find_bottleneck(list(tl.values())) == "Cutting"

    summary = summarize(problem, sched, deadlines)
    assert summary.job_count == 3
    assert summary.met_deadline_count == 3
    assert summary.at_risk_count == 2
    assert summary.late_count == 0
    assert summary.on_time_pct == 100.0
    assert summary.total_tardiness_h == 0.0
    assert summary.max_tardiness_h == 0.0
    assert summary.makespan_h == 7.0
    assert summary.avg_utilization == 0.8571
    assert summary.bottleneck_type == "Cutting"

    monkeypatch.setattr(config, "AT_RISK_BUFFER_HOURS", 1.0)
    jr2 = {r.job_id: r for r in job_results(problem, sched, deadlines)}
    assert [jr2[k].status for k in ("J1", "J2", "J3")] == [
        config.STATUS_AT_RISK,
        config.STATUS_ON_TIME,
        config.STATUS_ON_TIME,
    ]


def test_case_b_late_jobs_edd_and_spt() -> None:
    problem, deadlines = _case_b()

    edd = build_schedule(problem, "EDD", deadlines)
    edd_jr = {r.job_id: r for r in job_results(problem, edd, deadlines)}
    assert edd_jr["J1"].finish_h == 3.0
    assert edd_jr["J1"].slack_h == 0.0
    assert edd_jr["J1"].status == config.STATUS_AT_RISK
    assert edd_jr["J2"].finish_h == 5.0
    assert edd_jr["J2"].slack_h == -1.0
    assert edd_jr["J2"].tardiness_h == 1.0
    assert edd_jr["J2"].status == config.STATUS_LATE

    edd_sum = summarize(problem, edd, deadlines)
    assert edd_sum.met_deadline_count == 1
    assert edd_sum.at_risk_count == 1
    assert edd_sum.late_count == 1
    assert edd_sum.on_time_pct == 50.0
    assert edd_sum.total_tardiness_h == 1.0
    assert edd_sum.max_tardiness_h == 1.0
    assert edd_sum.makespan_h == 5.0
    assert edd_sum.avg_utilization == 1.0
    assert edd_sum.bottleneck_type == "Cutting"

    spt = build_schedule(problem, "SPT", deadlines)
    spt_jr = {r.job_id: r for r in job_results(problem, spt, deadlines)}
    assert spt_jr["J1"].status == config.STATUS_LATE
    assert spt_jr["J1"].tardiness_h == 2.0
    assert spt_jr["J2"].status == config.STATUS_AT_RISK
    assert spt_jr["J2"].slack_h == 2.0
    assert summarize(problem, spt, deadlines).total_tardiness_h == 2.0


def test_metrics_edge_cases() -> None:
    problem, deadlines = _case_b()
    partial_sched = Schedule("EDD", (ScheduledOperation("J1", 1, "M1", "Cutting", 0.0, 3.0),))
    with pytest.raises(ValueError):
        job_results(problem, partial_sched, deadlines)
    with pytest.raises(ValueError):
        job_results(problem, build_schedule(problem, "EDD", deadlines), {"J1": 3.0})

    empty_problem = ProblemData(jobs=(), operations=(), machines=(Machine("M1", "Cutting"),))
    with pytest.raises(ValueError):
        summarize(empty_problem, Schedule("EDD", ()), {})

    # Unused machine appears with 0.0 utilization; single job has no wait -> bottleneck None
    one_job = _make_problem(
        [("J1", 1, [("Cutting", 2.0)])],
        [("M1", "Cutting"), ("M2", "Cutting")],
    )
    sched = build_schedule(one_job, "EDD", {"J1": 2.0})
    ml = {m.machine_id: m for m in machine_loads(one_job, sched)}
    assert ml["M2"].utilization == 0.0
    assert find_bottleneck(type_loads(one_job, sched)) is None
    assert find_bottleneck([]) is None

    # Exact deadline finish is not late (float safety)
    jr = job_results(one_job, sched, {"J1": 2.0})[0]
    assert jr.status != config.STATUS_LATE
    assert jr.tardiness_h == 0.0


def test_metrics_invariants_on_sample_data() -> None:
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    deadlines = deadlines_for(problem, date.fromisoformat(config.SAMPLE_PLAN_START))
    total_planned_h = sum(op.duration_hours for op in problem.operations)

    for rule in config.RULE_NAMES:
        sched = build_schedule(problem, rule, deadlines)
        s1 = summarize(problem, sched, deadlines)
        s2 = summarize(problem, sched, deadlines)
        assert s1 == s2

        jr = job_results(problem, sched, deadlines)
        assert s1.met_deadline_count + s1.late_count == s1.job_count
        assert s1.late_count == sum(1 for r in jr if r.status == config.STATUS_LATE)
        assert s1.total_tardiness_h == pytest.approx(sum(r.tardiness_h for r in jr))

        ml = machine_loads(problem, sched)
        assert all(0.0 <= m.utilization <= 1.0 for m in ml)
        assert sum(m.busy_h for m in ml) == pytest.approx(total_planned_h)
        assert all(w.wait_h >= 0.0 for w in operation_waits(sched))
