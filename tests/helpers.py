"""Shared test helpers for randomized, integration, and performance tests."""

from __future__ import annotations

import random
from datetime import date

import config
from scheduler.models import Breakdown, Job, Machine, Operation, ProblemData, Schedule


def random_problem(seed: int) -> tuple[ProblemData, dict[str, float]]:
    """Generate a deterministic random ProblemData and deadlines mapping."""
    rng = random.Random(seed)
    all_types = ["Cutting", "Welding", "Drilling", "Painting"]
    chosen_types = rng.sample(all_types, rng.randint(2, 4))

    machines: list[Machine] = []
    for mtype in chosen_types:
        prefix = mtype[:3].upper()
        for idx in range(1, rng.randint(1, 2) + 1):
            machines.append(Machine(machine_id=f"{prefix}-{idx}", machine_type=mtype))

    durations = [0.5 * i for i in range(1, 13)]
    due = date(2026, 12, 20)
    jobs: list[Job] = []
    operations: list[Operation] = []
    deadlines: dict[str, float] = {}

    num_jobs = rng.randint(3, 15)
    for j_idx in range(1, num_jobs + 1):
        jid = f"J{j_idx:02d}"
        jobs.append(
            Job(
                job_id=jid,
                customer="Acme",
                product="Widget",
                priority=rng.randint(1, 3),
                due_date=due,
            )
        )
        deadlines[jid] = round(rng.uniform(-8.0, 60.0), 1)
        for seq in range(1, rng.randint(1, 5) + 1):
            operations.append(
                Operation(
                    job_id=jid,
                    op_seq=seq,
                    machine_type=rng.choice(chosen_types),
                    duration_hours=rng.choice(durations),
                )
            )

    return ProblemData(tuple(jobs), tuple(operations), tuple(machines)), deadlines


def assert_valid_schedule(problem: ProblemData, schedule: Schedule) -> None:
    """Assert all structural, precedence, and non-overlap invariants on a Schedule."""
    eps = config.EPSILON
    planned = {(op.job_id, op.op_seq): op for op in problem.operations}
    actual_keys = [(op.job_id, op.op_seq) for op in schedule.operations]
    assert len(actual_keys) == len(set(actual_keys)), "Duplicate operation in schedule"
    assert set(actual_keys) == set(planned.keys()), "Schedule operations do not match problem"

    machine_types = {m.machine_id: m.machine_type for m in problem.machines}
    by_machine: dict[str, list] = {}
    by_job: dict[str, list] = {}

    for op in schedule.operations:
        assert op.start_h >= -eps, f"Negative start_h for {op}"
        plan_op = planned[(op.job_id, op.op_seq)]
        assert machine_types.get(op.machine_id) == plan_op.machine_type, (
            f"Machine {op.machine_id} type mismatch for {op}"
        )
        assert op.machine_type == plan_op.machine_type, f"Operation type mismatch for {op}"
        assert abs(op.duration_h - plan_op.duration_hours) <= eps, (
            f"Duration mismatch for {op}: {op.duration_h} != {plan_op.duration_hours}"
        )
        by_machine.setdefault(op.machine_id, []).append(op)
        by_job.setdefault(op.job_id, []).append(op)

    for mid, m_ops in by_machine.items():
        ordered = sorted(m_ops, key=lambda o: o.start_h)
        for a, b in zip(ordered, ordered[1:]):
            assert a.end_h <= b.start_h + eps, f"Overlap on {mid}: {a} vs {b}"

    for jid, j_ops in by_job.items():
        ordered = sorted(j_ops, key=lambda o: o.op_seq)
        assert [o.op_seq for o in ordered] == list(range(1, len(ordered) + 1)), (
            f"Non-sequential op_seq for {jid}"
        )
        for a, b in zip(ordered, ordered[1:]):
            assert a.end_h <= b.start_h + eps, f"Precedence violation in {jid}: {a} vs {b}"


def assert_valid_replan(
    problem: ProblemData,
    baseline: Schedule,
    revised: Schedule,
    breakdown: Breakdown,
) -> None:
    """Assert revised schedule validity, frozen preservation, and downtime avoidance."""
    assert_valid_schedule(problem, revised)
    eps = config.EPSILON
    b = breakdown.start_h

    frozen_ops = []
    replanned_keys = set()
    for op in baseline.operations:
        if op.end_h <= b + eps:
            frozen_ops.append(op)
        elif op.start_h < b - eps and op.end_h > b + eps and op.machine_id != breakdown.machine_id:
            frozen_ops.append(op)
        else:
            replanned_keys.add((op.job_id, op.op_seq))

    rev_set = set(revised.operations)
    for fop in frozen_ops:
        assert fop in rev_set, f"Frozen operation {fop} missing or altered in revised schedule"

    for op in revised.operations:
        if (op.job_id, op.op_seq) in replanned_keys:
            assert op.start_h >= b - eps, f"Replanned op {op} started before breakdown {b}"
        if op.machine_id == breakdown.machine_id:
            assert op.end_h <= breakdown.start_h + eps or op.start_h >= breakdown.end_h - eps, (
                f"Operation {op} overlaps downtime {breakdown}"
            )
