"""Deterministic event-driven job-shop scheduling engine."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date

import config
from scheduler.models import Operation, ProblemData, Schedule, ScheduledOperation
from scheduler.rules import Candidate, order_candidates
from scheduler.working_calendar import deadline_hours, to_datetime


def deadlines_for(problem: ProblemData, plan_start: date) -> dict[str, float]:
    """Compute working-hour deadlines for every job in the problem."""
    return {
        job.job_id: deadline_hours(job.due_date, plan_start)
        for job in problem.jobs
    }


def _validate_common(
    problem: ProblemData,
    rule_name: str,
    deadlines: Mapping[str, float],
    now: float,
    machine_available_from: Mapping[str, float] | None,
) -> None:
    """Validate rule, problem, deadlines, and availability inputs."""
    if rule_name not in config.RULE_NAMES:
        raise ValueError(
            f"Unknown rule '{rule_name}'. Expected one of: {', '.join(config.RULE_NAMES)}."
        )
    if not math.isfinite(now) or now < 0:
        raise ValueError(f"now must be a finite number >= 0 (got {now}).")
    if not problem.jobs:
        raise ValueError("Problem contains no jobs.")

    known_machines = {m.machine_id for m in problem.machines}
    if machine_available_from:
        for mid in machine_available_from:
            if mid not in known_machines:
                raise ValueError(f"Unknown machine_id '{mid}' in machine_available_from.")

    machine_types = set(problem.machine_types())
    for op in problem.operations:
        if op.machine_type not in machine_types:
            raise ValueError(
                f"Operation ({op.job_id}, {op.op_seq}) requires machine_type "
                f"'{op.machine_type}', which has no available machines."
            )

    for job in problem.jobs:
        if job.job_id not in deadlines:
            raise ValueError(f"Missing deadline entry for job '{job.job_id}'.")


def _validate_frozen(
    problem: ProblemData,
    frozen: Sequence[ScheduledOperation],
) -> dict[str, list[ScheduledOperation]]:
    """Validate frozen operations and return them grouped and sorted by job_id."""
    problem_ops = {(op.job_id, op.op_seq) for op in problem.operations}
    seen: set[tuple[str, int]] = set()
    by_job: dict[str, list[ScheduledOperation]] = {}

    for fop in frozen:
        key = (fop.job_id, fop.op_seq)
        if key not in problem_ops:
            raise ValueError(f"Frozen operation {key} is not part of the problem.")
        if key in seen:
            raise ValueError(f"Duplicate frozen operation {key}.")
        seen.add(key)
        by_job.setdefault(fop.job_id, []).append(fop)

    for jid, f_ops in by_job.items():
        f_ops.sort(key=lambda o: o.op_seq)
        expected_prefix = list(range(1, len(f_ops) + 1))
        actual_seqs = [o.op_seq for o in f_ops]
        if actual_seqs != expected_prefix:
            raise ValueError(
                f"Frozen operations for job '{jid}' must form a prefix 1..{len(f_ops)} "
                f"(got {actual_seqs})."
            )

    return by_job


def _dispatch(
    problem: ProblemData,
    rule_name: str,
    deadlines: Mapping[str, float],
    frozen: Sequence[ScheduledOperation],
    now: float,
    machine_available_from: Mapping[str, float] | None,
) -> tuple[ScheduledOperation, ...]:
    """Run greedy list dispatching for all operations not in frozen."""
    prec = config.TIME_PRECISION
    frozen_by_job = _validate_frozen(problem, frozen)
    avail = dict(machine_available_from) if machine_available_from else {}

    jobs_by_id = {job.job_id: job for job in problem.jobs}
    job_ops: dict[str, tuple[Operation, ...]] = {
        job.job_id: problem.operations_for(job.job_id) for job in problem.jobs
    }
    machines_sorted = sorted(problem.machines, key=lambda m: m.machine_id)

    frozen_end_by_machine: dict[str, float] = {}
    for fop in frozen:
        prev = frozen_end_by_machine.get(fop.machine_id, 0.0)
        if fop.end_h > prev:
            frozen_end_by_machine[fop.machine_id] = fop.end_h

    machine_free: dict[str, float] = {
        m.machine_id: round(
            max(now, frozen_end_by_machine.get(m.machine_id, 0.0), avail.get(m.machine_id, 0.0)),
            prec,
        )
        for m in machines_sorted
    }
    next_index: dict[str, int] = {
        jid: len(frozen_by_job.get(jid, [])) for jid in job_ops
    }
    ready_at: dict[str, float] = {
        jid: round(
            max(now, frozen_by_job[jid][-1].end_h if jid in frozen_by_job else 0.0),
            prec,
        )
        for jid in job_ops
    }

    scheduled: list[ScheduledOperation] = []

    while any(next_index[jid] < len(job_ops[jid]) for jid in job_ops):
        min_free_by_type: dict[str, float] = {}
        for m in machines_sorted:
            f_time = machine_free[m.machine_id]
            if m.machine_type not in min_free_by_type or f_time < min_free_by_type[m.machine_type]:
                min_free_by_type[m.machine_type] = f_time

        earliest_starts: list[float] = []
        for jid, ops in job_ops.items():
            idx = next_index[jid]
            if idx < len(ops):
                next_op = ops[idx]
                est = round(
                    max(ready_at[jid], min_free_by_type[next_op.machine_type]),
                    prec,
                )
                earliest_starts.append(est)

        t = min(earliest_starts)
        assigned_jobs: set[str] = set()
        assigned_any = False

        for m in machines_sorted:
            if machine_free[m.machine_id] > t:
                continue

            candidates: list[Candidate] = []
            for jid, ops in job_ops.items():
                if jid in assigned_jobs:
                    continue
                idx = next_index[jid]
                if idx >= len(ops):
                    continue
                next_op = ops[idx]
                if next_op.machine_type != m.machine_type:
                    continue
                if ready_at[jid] > t:
                    continue

                remaining_h = round(
                    sum(op.duration_hours for op in ops[idx:]),
                    prec,
                )
                candidates.append(
                    Candidate(
                        job_id=jid,
                        op_seq=next_op.op_seq,
                        machine_type=next_op.machine_type,
                        duration_hours=next_op.duration_hours,
                        priority=jobs_by_id[jid].priority,
                        deadline_h=float(deadlines[jid]),
                        remaining_h=remaining_h,
                    )
                )

            if not candidates:
                continue

            chosen = order_candidates(rule_name, candidates, t)[0]
            end_h = round(t + chosen.duration_hours, prec)
            scheduled.append(
                ScheduledOperation(
                    job_id=chosen.job_id,
                    op_seq=chosen.op_seq,
                    machine_id=m.machine_id,
                    machine_type=m.machine_type,
                    start_h=t,
                    end_h=end_h,
                )
            )
            machine_free[m.machine_id] = end_h
            ready_at[chosen.job_id] = end_h
            next_index[chosen.job_id] += 1
            assigned_jobs.add(chosen.job_id)
            assigned_any = True

        if not assigned_any:
            raise RuntimeError("Scheduler stalled: no operation assigned in step.")

    scheduled.sort(key=lambda op: (op.start_h, op.machine_id, op.job_id))
    return tuple(scheduled)


def schedule_remaining(
    problem: ProblemData,
    rule_name: str,
    deadlines: Mapping[str, float],
    frozen: Sequence[ScheduledOperation],
    now: float,
    machine_available_from: Mapping[str, float] | None = None,
) -> tuple[ScheduledOperation, ...]:
    """Schedule all operations not in frozen starting from time now."""
    _validate_common(problem, rule_name, deadlines, now, machine_available_from)
    return _dispatch(problem, rule_name, deadlines, frozen, now, machine_available_from)


def build_schedule(
    problem: ProblemData,
    rule_name: str,
    deadlines: Mapping[str, float],
) -> Schedule:
    """Build a deterministic schedule using greedy list dispatching."""
    ops = schedule_remaining(problem, rule_name, deadlines, frozen=(), now=0.0)
    return Schedule(rule_name=rule_name, operations=ops)


def schedule_to_records(schedule: Schedule, plan_start: date) -> list[dict]:
    """Convert a Schedule into sorted dictionary records with real datetimes."""
    sorted_ops = sorted(
        schedule.operations,
        key=lambda op: (op.start_h, op.machine_id, op.job_id),
    )
    return [
        {
            "job_id": op.job_id,
            "op_seq": op.op_seq,
            "machine_id": op.machine_id,
            "machine_type": op.machine_type,
            "start_h": op.start_h,
            "end_h": op.end_h,
            "duration_h": op.duration_h,
            "start": to_datetime(op.start_h, plan_start),
            "end": to_datetime(op.end_h, plan_start, is_end=True),
        }
        for op in sorted_ops
    ]
