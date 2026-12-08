"""Schedule performance metrics including on-time percentage, tardiness, and bottlenecks."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import config
from scheduler.models import ProblemData, Schedule, ScheduledOperation


@dataclass(frozen=True)
class JobResult:
    """Per-job schedule outcome and status."""

    job_id: str
    customer: str
    product: str
    priority: int
    deadline_h: float
    finish_h: float
    slack_h: float
    tardiness_h: float
    status: str


@dataclass(frozen=True)
class OperationWait:
    """Queueing wait time for a scheduled operation."""

    job_id: str
    op_seq: int
    machine_type: str
    ready_h: float
    start_h: float
    wait_h: float


@dataclass(frozen=True)
class MachineLoad:
    """Busy hours and utilization for a single machine."""

    machine_id: str
    machine_type: str
    busy_h: float
    utilization: float
    operation_count: int


@dataclass(frozen=True)
class TypeLoad:
    """Aggregated load and queueing wait time for a machine type."""

    machine_type: str
    machine_count: int
    busy_h: float
    utilization: float
    total_wait_h: float


@dataclass(frozen=True)
class ScheduleMetrics:
    """Summary KPIs for a complete schedule."""

    rule_name: str
    job_count: int
    met_deadline_count: int
    at_risk_count: int
    late_count: int
    on_time_pct: float
    total_tardiness_h: float
    max_tardiness_h: float
    makespan_h: float
    avg_utilization: float
    bottleneck_type: str | None


def job_results(
    problem: ProblemData,
    schedule: Schedule,
    deadlines: Mapping[str, float],
) -> list[JobResult]:
    """Compute per-job completion, slack, tardiness, and status sorted by job_id."""
    prec = config.TIME_PRECISION
    results: list[JobResult] = []
    for job in sorted(problem.jobs, key=lambda j: j.job_id):
        if job.job_id not in deadlines:
            raise ValueError(f"Missing deadline for job {job.job_id}")
        try:
            raw_finish = schedule.job_finish_h(job.job_id)
        except KeyError as exc:
            raise ValueError(f"Schedule has no operations for job {job.job_id}") from exc

        deadline_h = round(float(deadlines[job.job_id]), prec)
        finish_h = round(raw_finish, prec)
        slack_h = round(deadline_h - finish_h, prec)
        is_late = finish_h > deadline_h + config.EPSILON
        tardiness_h = round(max(0.0, finish_h - deadline_h), prec) if is_late else 0.0

        if is_late:
            status = config.STATUS_LATE
        elif slack_h < config.AT_RISK_BUFFER_HOURS:
            status = config.STATUS_AT_RISK
        else:
            status = config.STATUS_ON_TIME

        results.append(
            JobResult(
                job_id=job.job_id,
                customer=job.customer,
                product=job.product,
                priority=job.priority,
                deadline_h=deadline_h,
                finish_h=finish_h,
                slack_h=slack_h,
                tardiness_h=tardiness_h,
                status=status,
            )
        )
    return results


def operation_waits(schedule: Schedule) -> list[OperationWait]:
    """Compute ready time and wait time for each operation, sorted by job_id and op_seq."""
    prec = config.TIME_PRECISION
    by_job: dict[str, list[ScheduledOperation]] = {}
    for op in schedule.operations:
        by_job.setdefault(op.job_id, []).append(op)

    waits: list[OperationWait] = []
    for jid in sorted(by_job):
        prev_end = 0.0
        for op in sorted(by_job[jid], key=lambda o: o.op_seq):
            ready_h = round(prev_end, prec)
            start_h = round(op.start_h, prec)
            wait_h = round(max(0.0, start_h - ready_h), prec)
            waits.append(
                OperationWait(
                    job_id=op.job_id,
                    op_seq=op.op_seq,
                    machine_type=op.machine_type,
                    ready_h=ready_h,
                    start_h=start_h,
                    wait_h=wait_h,
                )
            )
            prev_end = op.end_h
    return waits


def machine_loads(problem: ProblemData, schedule: Schedule) -> list[MachineLoad]:
    """Compute busy hours, utilization, and operation count for every machine."""
    prec = config.TIME_PRECISION
    makespan = schedule.makespan_h
    ops_by_machine: dict[str, list[ScheduledOperation]] = {}
    for op in schedule.operations:
        ops_by_machine.setdefault(op.machine_id, []).append(op)

    loads: list[MachineLoad] = []
    for machine in sorted(problem.machines, key=lambda m: m.machine_id):
        m_ops = ops_by_machine.get(machine.machine_id, [])
        busy_h = round(sum(op.duration_h for op in m_ops), prec)
        utilization = round(busy_h / makespan, 4) if makespan > 0 else 0.0
        loads.append(
            MachineLoad(
                machine_id=machine.machine_id,
                machine_type=machine.machine_type,
                busy_h=busy_h,
                utilization=utilization,
                operation_count=len(m_ops),
            )
        )
    return loads


def type_loads(problem: ProblemData, schedule: Schedule) -> list[TypeLoad]:
    """Compute aggregated load and total wait time per machine type."""
    prec = config.TIME_PRECISION
    makespan = schedule.makespan_h
    m_loads = machine_loads(problem, schedule)
    waits = operation_waits(schedule)

    loads: list[TypeLoad] = []
    for mtype in problem.machine_types():
        type_machines = [m for m in m_loads if m.machine_type == mtype]
        count = len(type_machines)
        busy_h = round(sum(m.busy_h for m in type_machines), prec)
        utilization = (
            round(busy_h / (count * makespan), 4)
            if makespan > 0 and count > 0
            else 0.0
        )
        total_wait_h = round(
            sum(w.wait_h for w in waits if w.machine_type == mtype),
            prec,
        )
        loads.append(
            TypeLoad(
                machine_type=mtype,
                machine_count=count,
                busy_h=busy_h,
                utilization=utilization,
                total_wait_h=total_wait_h,
            )
        )
    return loads


def find_bottleneck(loads: list[TypeLoad]) -> str | None:
    """Return the machine type with the highest wait time, or None if no waiting occurred."""
    if not loads or all(load.total_wait_h <= 0.0 for load in loads):
        return None
    best = min(
        loads,
        key=lambda load: (-load.total_wait_h, -load.utilization, load.machine_type),
    )
    return best.machine_type


def summarize(
    problem: ProblemData,
    schedule: Schedule,
    deadlines: Mapping[str, float],
) -> ScheduleMetrics:
    """Compute summary KPIs for the given problem and schedule."""
    if not problem.jobs:
        raise ValueError("Problem contains no jobs.")

    prec = config.TIME_PRECISION
    j_results = job_results(problem, schedule, deadlines)
    job_count = len(j_results)
    late_count = sum(1 for r in j_results if r.status == config.STATUS_LATE)
    met_deadline_count = job_count - late_count
    at_risk_count = sum(1 for r in j_results if r.status == config.STATUS_AT_RISK)
    on_time_pct = round((met_deadline_count / job_count) * 100.0, 1)
    total_tardiness_h = round(sum(r.tardiness_h for r in j_results), prec)
    max_tardiness_h = round(max(r.tardiness_h for r in j_results), prec)
    makespan_h = round(schedule.makespan_h, prec)

    m_loads = machine_loads(problem, schedule)
    avg_utilization = (
        round(sum(m.utilization for m in m_loads) / len(m_loads), 4)
        if m_loads
        else 0.0
    )
    bottleneck_type = find_bottleneck(type_loads(problem, schedule))

    return ScheduleMetrics(
        rule_name=schedule.rule_name,
        job_count=job_count,
        met_deadline_count=met_deadline_count,
        at_risk_count=at_risk_count,
        late_count=late_count,
        on_time_pct=on_time_pct,
        total_tardiness_h=total_tardiness_h,
        max_tardiness_h=max_tardiness_h,
        makespan_h=makespan_h,
        avg_utilization=avg_utilization,
        bottleneck_type=bottleneck_type,
    )
