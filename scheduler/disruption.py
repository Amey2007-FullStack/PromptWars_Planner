"""Machine breakdown rescheduling and before/after impact analysis."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import config
from scheduler import advisor, engine, metrics
from scheduler.models import Breakdown, ProblemData, Schedule, ScheduledOperation


@dataclass(frozen=True)
class JobChange:
    """Before/after finish and status comparison for one job."""

    job_id: str
    baseline_finish_h: float
    revised_finish_h: float
    delay_h: float
    baseline_status: str
    revised_status: str


@dataclass(frozen=True)
class DisruptionImpact:
    """Full before/after impact summary for a machine breakdown."""

    breakdown: Breakdown
    baseline_rule: str
    revised_rule: str
    lost_work_h: float
    replanned_op_count: int
    job_changes: tuple[JobChange, ...]
    delayed_jobs: tuple[str, ...]
    newly_late: tuple[str, ...]
    no_longer_late: tuple[str, ...]
    before: metrics.ScheduleMetrics
    after: metrics.ScheduleMetrics


def validate_breakdown(problem: ProblemData, breakdown: Breakdown) -> None:
    """Validate breakdown machine_id, start_h, and duration_h."""
    known = sorted(m.machine_id for m in problem.machines)
    if breakdown.machine_id not in known:
        raise ValueError(
            f"Unknown machine_id '{breakdown.machine_id}'. "
            f"Known machines: {', '.join(known)}."
        )
    if not math.isfinite(breakdown.start_h) or breakdown.start_h < 0:
        raise ValueError(
            f"Breakdown start_h must be a finite number >= 0 "
            f"(got {breakdown.start_h})."
        )
    if not math.isfinite(breakdown.duration_h) or breakdown.duration_h <= 0:
        raise ValueError(
            "Breakdown duration_h must be a finite number > 0 "
            f"(got {breakdown.duration_h})."
        )


def split_baseline(
    baseline: Schedule,
    breakdown: Breakdown,
) -> tuple[tuple[ScheduledOperation, ...], tuple[ScheduledOperation, ...], float]:
    """Split baseline operations into frozen and replanned tuples plus lost work hours."""
    b = breakdown.start_h
    eps = config.EPSILON
    frozen: list[ScheduledOperation] = []
    replanned: list[ScheduledOperation] = []
    lost_work_h = 0.0

    for op in baseline.operations:
        if op.end_h <= b + eps:
            frozen.append(op)
        elif op.start_h < b - eps and op.end_h > b + eps:
            if op.machine_id == breakdown.machine_id:
                replanned.append(op)
                lost_work_h += b - op.start_h
            else:
                frozen.append(op)
        else:
            replanned.append(op)

    def _sort_key(op: ScheduledOperation) -> tuple[float, str, str]:
        return (op.start_h, op.machine_id, op.job_id)

    frozen.sort(key=_sort_key)
    replanned.sort(key=_sort_key)
    return (
        tuple(frozen),
        tuple(replanned),
        round(lost_work_h, config.TIME_PRECISION),
    )


def _validate_baseline_matches_problem(
    problem: ProblemData,
    baseline: Schedule,
) -> None:
    """Ensure baseline contains every problem operation exactly once."""
    expected = {(op.job_id, op.op_seq) for op in problem.operations}
    actual_list = [(op.job_id, op.op_seq) for op in baseline.operations]
    if len(actual_list) != len(set(actual_list)):
        raise ValueError("Baseline schedule contains duplicate operations.")
    if set(actual_list) != expected:
        raise ValueError("Baseline schedule does not match the problem operations.")


def replan(
    problem: ProblemData,
    baseline: Schedule,
    breakdown: Breakdown,
    deadlines: Mapping[str, float],
    rule_name: str | None = None,
) -> Schedule:
    """Re-plan remaining and interrupted operations around a machine breakdown."""
    validate_breakdown(problem, breakdown)
    _validate_baseline_matches_problem(problem, baseline)

    target_rule = baseline.rule_name if rule_name is None else rule_name
    frozen, _, _ = split_baseline(baseline, breakdown)
    new_ops = engine.schedule_remaining(
        problem,
        target_rule,
        deadlines,
        frozen=frozen,
        now=breakdown.start_h,
        machine_available_from={breakdown.machine_id: breakdown.end_h},
    )
    combined = sorted(
        (*frozen, *new_ops),
        key=lambda op: (op.start_h, op.machine_id, op.job_id),
    )
    return Schedule(rule_name=target_rule, operations=tuple(combined))


def assess_impact(
    problem: ProblemData,
    baseline: Schedule,
    revised: Schedule,
    deadlines: Mapping[str, float],
    breakdown: Breakdown,
) -> DisruptionImpact:
    """Compute before/after KPIs and job-level delay changes for a breakdown."""
    validate_breakdown(problem, breakdown)
    before = metrics.summarize(problem, baseline, deadlines)
    after = metrics.summarize(problem, revised, deadlines)

    before_jobs = {
        r.job_id: r for r in metrics.job_results(problem, baseline, deadlines)
    }
    after_jobs = {
        r.job_id: r for r in metrics.job_results(problem, revised, deadlines)
    }

    changes: list[JobChange] = []
    for jid in sorted(before_jobs):
        b_res = before_jobs[jid]
        a_res = after_jobs[jid]
        delay_h = round(a_res.finish_h - b_res.finish_h, config.TIME_PRECISION)
        changes.append(
            JobChange(
                job_id=jid,
                baseline_finish_h=b_res.finish_h,
                revised_finish_h=a_res.finish_h,
                delay_h=delay_h,
                baseline_status=b_res.status,
                revised_status=a_res.status,
            )
        )

    delayed = tuple(
        jc.job_id
        for jc in sorted(
            (jc for jc in changes if jc.delay_h > config.EPSILON),
            key=lambda jc: (-jc.delay_h, jc.job_id),
        )
    )
    newly_late = tuple(
        sorted(
            jc.job_id
            for jc in changes
            if jc.baseline_status != config.STATUS_LATE
            and jc.revised_status == config.STATUS_LATE
        )
    )
    no_longer_late = tuple(
        sorted(
            jc.job_id
            for jc in changes
            if jc.baseline_status == config.STATUS_LATE
            and jc.revised_status != config.STATUS_LATE
        )
    )

    _, replanned_ops, lost_work_h = split_baseline(baseline, breakdown)

    return DisruptionImpact(
        breakdown=breakdown,
        baseline_rule=baseline.rule_name,
        revised_rule=revised.rule_name,
        lost_work_h=lost_work_h,
        replanned_op_count=len(replanned_ops),
        job_changes=tuple(changes),
        delayed_jobs=delayed,
        newly_late=newly_late,
        no_longer_late=no_longer_late,
        before=before,
        after=after,
    )


def replan_all_rules(
    problem: ProblemData,
    baseline: Schedule,
    breakdown: Breakdown,
    deadlines: Mapping[str, float],
    rule_names: Sequence[str] | None = None,
) -> list[advisor.RuleResult]:
    """Re-plan from the same frozen state across multiple dispatching rules."""
    names = list(config.RULE_NAMES) if rule_names is None else list(rule_names)
    if not names:
        raise ValueError("rule_names must not be empty.")

    results: list[advisor.RuleResult] = []
    for name in names:
        revised = replan(problem, baseline, breakdown, deadlines, rule_name=name)
        summary = metrics.summarize(problem, revised, deadlines)
        j_res = tuple(metrics.job_results(problem, revised, deadlines))
        results.append(
            advisor.RuleResult(
                rule_name=name,
                schedule=revised,
                metrics=summary,
                job_results=j_res,
            )
        )
    return results
