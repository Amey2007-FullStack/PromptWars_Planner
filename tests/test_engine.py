from datetime import date, datetime

import pytest

import config
from scheduler.engine import (
    build_schedule,
    deadlines_for,
    schedule_remaining,
    schedule_to_records,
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
    jobs_spec: list[tuple[str, list[tuple[str, float]]]],
    machines_spec: list[tuple[str, str]],
) -> ProblemData:
    dummy_due = date(2026, 12, 15)
    jobs = tuple(Job(jid, "Cust", "Prod", 1, dummy_due) for jid, _ in jobs_spec)
    ops = tuple(
        Operation(jid, seq, mtype, dur)
        for jid, op_list in jobs_spec
        for seq, (mtype, dur) in enumerate(op_list, start=1)
    )
    machines = tuple(Machine(mid, mtype) for mid, mtype in machines_spec)
    return ProblemData(jobs=jobs, operations=ops, machines=machines)


def test_edd_two_machine_types() -> None:
    problem = _make_problem(
        [
            ("J1", [("Cutting", 2.0), ("Welding", 3.0)]),
            ("J2", [("Cutting", 1.0), ("Welding", 2.0)]),
            ("J3", [("Cutting", 3.0), ("Welding", 1.0)]),
        ],
        [("CUT-1", "Cutting"), ("WELD-1", "Welding")],
    )
    sched = build_schedule(problem, "EDD", {"J1": 6.0, "J2": 5.0, "J3": 12.0})
    cut = [(op.job_id, op.start_h, op.end_h) for op in sched.operations if op.machine_id == "CUT-1"]
    weld = [(op.job_id, op.start_h, op.end_h) for op in sched.operations if op.machine_id == "WELD-1"]
    assert cut == [("J2", 0.0, 1.0), ("J1", 1.0, 3.0), ("J3", 3.0, 6.0)]
    assert weld == [("J2", 1.0, 3.0), ("J1", 3.0, 6.0), ("J3", 6.0, 7.0)]
    assert sched.makespan_h == 7.0


def test_spt_one_machine() -> None:
    problem = _make_problem(
        [
            ("J1", [("Cutting", 3.0)]),
            ("J2", [("Cutting", 1.0)]),
            ("J3", [("Cutting", 2.0)]),
        ],
        [("M1", "Cutting")],
    )
    sched = build_schedule(problem, "SPT", {"J1": 10.0, "J2": 10.0, "J3": 10.0})
    got = [(op.job_id, op.start_h, op.end_h) for op in sched.operations]
    assert got == [("J2", 0.0, 1.0), ("J3", 1.0, 3.0), ("J1", 3.0, 6.0)]


def test_cr_differs_from_edd() -> None:
    problem = _make_problem(
        [
            ("J1", [("Cutting", 6.0)]),
            ("J2", [("Cutting", 1.0)]),
        ],
        [("M1", "Cutting")],
    )
    deadlines = {"J1": 8.0, "J2": 7.0}
    edd = build_schedule(problem, "EDD", deadlines)
    cr = build_schedule(problem, "CR", deadlines)
    assert [(op.job_id, op.start_h, op.end_h) for op in edd.operations] == [
        ("J2", 0.0, 1.0),
        ("J1", 1.0, 7.0),
    ]
    assert [(op.job_id, op.start_h, op.end_h) for op in cr.operations] == [
        ("J1", 0.0, 6.0),
        ("J2", 6.0, 7.0),
    ]


def test_parallel_machines_deterministic() -> None:
    problem = _make_problem(
        [
            ("J1", [("Cutting", 4.0)]),
            ("J2", [("Cutting", 4.0)]),
            ("J3", [("Cutting", 4.0)]),
        ],
        [("CUT-1", "Cutting"), ("CUT-2", "Cutting")],
    )
    sched = build_schedule(problem, "EDD", {"J1": 10.0, "J2": 10.0, "J3": 10.0})
    got = [(op.job_id, op.machine_id, op.start_h, op.end_h) for op in sched.operations]
    assert got == [
        ("J1", "CUT-1", 0.0, 4.0),
        ("J2", "CUT-2", 0.0, 4.0),
        ("J3", "CUT-1", 4.0, 8.0),
    ]


def test_waiting_for_previous_operation() -> None:
    # At t=0: CUT-1 takes J1 op1 (0-2, ready_at[J1]=2), so J1's Welding is not ready at t=0.
    # WELD-1 therefore runs J2 (0-5); J1 Welding waits until WELD-1 is free at t=5 (5-7).
    problem = _make_problem(
        [
            ("J1", [("Cutting", 2.0), ("Welding", 2.0)]),
            ("J2", [("Welding", 5.0)]),
        ],
        [("CUT-1", "Cutting"), ("WELD-1", "Welding")],
    )
    sched = build_schedule(problem, "EDD", {"J1": 10.0, "J2": 20.0})
    weld = [(op.job_id, op.start_h, op.end_h) for op in sched.operations if op.machine_id == "WELD-1"]
    assert weld == [("J2", 0.0, 5.0), ("J1", 5.0, 7.0)]


def test_invariants_on_sample_data_all_rules() -> None:
    jobs_df, ops_df, machines_df = load_sample_frames()
    res = validate_all(jobs_df, ops_df, machines_df)
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)

    plan_start = date.fromisoformat(config.SAMPLE_PLAN_START)
    deadlines = deadlines_for(problem, plan_start)
    machine_types = {m.machine_id: m.machine_type for m in problem.machines}
    planned_ops = {(op.job_id, op.op_seq): op for op in problem.operations}

    for rule in config.RULE_NAMES:
        sched = build_schedule(problem, rule, deadlines)
        sched2 = build_schedule(problem, rule, deadlines)
        assert sched == sched2

        assert len(sched.operations) == 44
        seen_keys = [(op.job_id, op.op_seq) for op in sched.operations]
        assert len(set(seen_keys)) == 44

        by_machine: dict[str, list[ScheduledOperation]] = {}
        by_job: dict[str, list[ScheduledOperation]] = {}
        for op in sched.operations:
            assert op.start_h >= 0.0
            planned = planned_ops[(op.job_id, op.op_seq)]
            assert op.duration_h == planned.duration_hours
            assert op.machine_type == planned.machine_type
            assert machine_types[op.machine_id] == op.machine_type
            by_machine.setdefault(op.machine_id, []).append(op)
            by_job.setdefault(op.job_id, []).append(op)

        for m_ops in by_machine.values():
            ordered = sorted(m_ops, key=lambda o: o.start_h)
            for a, b in zip(ordered, ordered[1:]):
                assert a.end_h <= b.start_h

        for j_ops in by_job.values():
            ordered = sorted(j_ops, key=lambda o: o.op_seq)
            assert [o.op_seq for o in ordered] == list(range(1, len(ordered) + 1))
            for a, b in zip(ordered, ordered[1:]):
                assert a.end_h <= b.start_h


def test_schedule_to_records() -> None:
    sched = Schedule(
        "EDD",
        (
            ScheduledOperation("J2", 1, "CUT-2", "Cutting", 6.0, 10.0),
            ScheduledOperation("J1", 1, "CUT-1", "Cutting", 0.0, 4.0),
        ),
    )
    records = schedule_to_records(sched, date(2026, 12, 11))  # Friday
    assert [r["job_id"] for r in records] == ["J1", "J2"]
    expected_keys = {
        "job_id",
        "op_seq",
        "machine_id",
        "machine_type",
        "start_h",
        "end_h",
        "duration_h",
        "start",
        "end",
    }
    assert set(records[0].keys()) == expected_keys
    assert records[1]["start"] == datetime(2026, 12, 11, 14, 0)
    assert records[1]["end"] == datetime(2026, 12, 12, 10, 0)


def test_build_schedule_error_cases() -> None:
    problem = _make_problem([("J1", [("Cutting", 2.0)])], [("CUT-1", "Cutting")])
    with pytest.raises(ValueError):
        build_schedule(problem, "UNKNOWN", {"J1": 8.0})
    with pytest.raises(ValueError):
        build_schedule(problem, "EDD", {})

    no_machine = _make_problem([("J1", [("Laser", 2.0)])], [("CUT-1", "Cutting")])
    with pytest.raises(ValueError):
        build_schedule(no_machine, "EDD", {"J1": 8.0})

    empty_problem = ProblemData(jobs=(), operations=(), machines=(Machine("CUT-1", "Cutting"),))
    with pytest.raises(ValueError):
        build_schedule(empty_problem, "EDD", {})


def test_schedule_helpers() -> None:
    empty = Schedule("EDD", ())
    assert empty.makespan_h == 0.0
    assert empty.job_ids() == ()
    with pytest.raises(KeyError):
        empty.job_finish_h("J1")

    sched = Schedule(
        "EDD",
        (
            ScheduledOperation("J2", 1, "CUT-1", "Cutting", 0.0, 3.0),
            ScheduledOperation("J1", 1, "CUT-1", "Cutting", 3.0, 5.0),
            ScheduledOperation("J1", 2, "WELD-1", "Welding", 5.0, 9.0),
        ),
    )
    assert sched.makespan_h == 9.0
    assert sched.job_ids() == ("J1", "J2")
    assert sched.job_finish_h("J1") == 9.0
    assert sched.job_finish_h("J2") == 3.0
    with pytest.raises(KeyError):
        sched.job_finish_h("J99")


def test_build_schedule_matches_schedule_remaining_on_sample() -> None:
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    deadlines = deadlines_for(problem, date.fromisoformat(config.SAMPLE_PLAN_START))

    for rule in config.RULE_NAMES:
        s1 = build_schedule(problem, rule, deadlines)
        s2 = Schedule(
            rule,
            schedule_remaining(problem, rule, deadlines, frozen=(), now=0.0),
        )
        assert s1 == s2


def test_schedule_remaining_now_and_machine_available_from() -> None:
    problem = _make_problem([("J1", [("Cutting", 2.0)])], [("M1", "Cutting")])
    ops1 = schedule_remaining(problem, "EDD", {"J1": 20.0}, frozen=(), now=3.0)
    assert [(op.start_h, op.end_h) for op in ops1] == [(3.0, 5.0)]

    ops2 = schedule_remaining(
        problem,
        "EDD",
        {"J1": 20.0},
        frozen=(),
        now=3.0,
        machine_available_from={"M1": 6.0},
    )
    assert [(op.start_h, op.end_h) for op in ops2] == [(6.0, 8.0)]


def test_schedule_remaining_error_cases() -> None:
    problem = _make_problem(
        [("J1", [("Cutting", 2.0), ("Welding", 2.0)])],
        [("CUT-1", "Cutting"), ("WELD-1", "Welding")],
    )
    deadlines = {"J1": 10.0}

    with pytest.raises(ValueError):
        schedule_remaining(
            problem,
            "EDD",
            deadlines,
            frozen=(ScheduledOperation("J99", 1, "CUT-1", "Cutting", 0.0, 2.0),),
            now=0.0,
        )
    with pytest.raises(ValueError):
        fop = ScheduledOperation("J1", 1, "CUT-1", "Cutting", 0.0, 2.0)
        schedule_remaining(problem, "EDD", deadlines, frozen=(fop, fop), now=0.0)
    with pytest.raises(ValueError):
        schedule_remaining(
            problem,
            "EDD",
            deadlines,
            frozen=(ScheduledOperation("J1", 2, "WELD-1", "Welding", 0.0, 2.0),),
            now=0.0,
        )
    with pytest.raises(ValueError):
        schedule_remaining(
            problem,
            "EDD",
            deadlines,
            frozen=(),
            now=0.0,
            machine_available_from={"NOPE": 5.0},
        )
    with pytest.raises(ValueError):
        schedule_remaining(problem, "EDD", deadlines, frozen=(), now=-1.0)
