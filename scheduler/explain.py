"""Plain-language explanations for schedules, late/at-risk jobs, and disruptions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import config
from scheduler import metrics
from scheduler.disruption import DisruptionImpact, JobChange
from scheduler.models import ProblemData, Schedule


@dataclass(frozen=True)
class JobExplanation:
    """Plain-language explanation for a single job's schedule outcome."""

    job_id: str
    status: str
    headline: str
    details: tuple[str, ...]


@dataclass(frozen=True)
class ImpactExplanation:
    """Plain-language summary and bullet lines for a breakdown impact."""

    summary: str
    lines: tuple[str, ...]


def plan_headline(summary: metrics.ScheduleMetrics) -> str:
    """Return a plain-language one-paragraph summary of a schedule's KPIs."""
    text = (
        f"{summary.met_deadline_count} of {summary.job_count} jobs finish on time "
        f"({summary.on_time_pct:.1f}%); {summary.late_count} late, "
        f"{summary.at_risk_count} at risk. Total lateness "
        f"{summary.total_tardiness_h:.1f}h; the plan finishes at working hour "
        f"{summary.makespan_h:.1f}."
    )
    if summary.bottleneck_type is not None:
        text += f" {summary.bottleneck_type} is the bottleneck."
    return text


def _job_headline(result: metrics.JobResult) -> str:
    """Format the one-sentence headline for a single job."""
    if result.status == config.STATUS_LATE:
        return (
            f"{result.job_id} ({result.customer}, {result.product}) is late by "
            f"{result.tardiness_h:.1f}h: it finishes at working hour "
            f"{result.finish_h:.1f} but was due by hour {result.deadline_h:.1f}."
        )
    if result.status == config.STATUS_AT_RISK:
        return (
            f"{result.job_id} ({result.customer}, {result.product}) meets its "
            f"deadline with only {result.slack_h:.1f}h to spare (finishes at hour "
            f"{result.finish_h:.1f}, due by hour {result.deadline_h:.1f})."
        )
    return (
        f"{result.job_id} ({result.customer}, {result.product}) is on schedule: "
        f"it finishes at working hour {result.finish_h:.1f}, {result.slack_h:.1f}h "
        f"before its deadline."
    )


def _job_details(
    result: metrics.JobResult,
    work_h: float,
    waits: list[metrics.OperationWait],
    summary: metrics.ScheduleMetrics,
    type_loads_map: dict[str, metrics.TypeLoad],
) -> tuple[str, ...]:
    """Build ordered detail lines explaining why a job is late or at risk."""
    if result.status == config.STATUS_ON_TIME:
        return ()

    lines: list[str] = []
    has_feasibility_line = False
    has_wait_line = False

    if result.deadline_h <= 0:
        lines.append(
            f"This job was already overdue when the plan starts "
            f"(deadline at working hour {result.deadline_h:.1f})."
        )
        has_feasibility_line = True
    elif work_h > result.deadline_h + config.EPSILON:
        lines.append(
            f"Even with no waiting it could not finish in time: it needs "
            f"{work_h:.1f}h of processing and its deadline is at hour "
            f"{result.deadline_h:.1f}."
        )
        has_feasibility_line = True

    total_wait = sum(w.wait_h for w in waits)
    if total_wait > config.EPSILON and waits:
        longest = min(waits, key=lambda w: (-w.wait_h, w.op_seq))
        lines.append(
            f"It spent {total_wait:.1f}h waiting for machines; the longest wait "
            f"was {longest.wait_h:.1f}h before operation {longest.op_seq} "
            f"({longest.machine_type})."
        )
        has_wait_line = True

        if longest.machine_type == summary.bottleneck_type:
            tload = type_loads_map[longest.machine_type]
            util_pct = tload.utilization * 100.0
            lines.append(
                f"{longest.machine_type} is this plan's bottleneck: its machines "
                f"were busy {util_pct:.0f}% of the time and jobs waited "
                f"{tload.total_wait_h:.1f}h in total for them."
            )
            if result.status == config.STATUS_LATE:
                lines.append(
                    f"Adding capacity on {longest.machine_type} or moving other "
                    f"work off it would help most."
                )

    if not has_feasibility_line and not has_wait_line:
        lines.append(
            "It never waited for a machine; its slack is small because its "
            "processing time almost fills the time available."
        )

    return tuple(lines)


def explain_jobs(
    problem: ProblemData,
    schedule: Schedule,
    deadlines: Mapping[str, float],
    include_on_time: bool = False,
) -> list[JobExplanation]:
    """Generate ordered plain-language explanations for jobs in the schedule."""
    summary = metrics.summarize(problem, schedule, deadlines)
    j_results = metrics.job_results(problem, schedule, deadlines)
    all_waits = metrics.operation_waits(schedule)
    t_loads = {t.machine_type: t for t in metrics.type_loads(problem, schedule)}

    waits_by_job: dict[str, list[metrics.OperationWait]] = {}
    for w in all_waits:
        waits_by_job.setdefault(w.job_id, []).append(w)

    work_by_job: dict[str, float] = {}
    for op in schedule.operations:
        work_by_job[op.job_id] = work_by_job.get(op.job_id, 0.0) + op.duration_h

    late = sorted(
        (r for r in j_results if r.status == config.STATUS_LATE),
        key=lambda r: (-r.tardiness_h, r.job_id),
    )
    at_risk = sorted(
        (r for r in j_results if r.status == config.STATUS_AT_RISK),
        key=lambda r: (r.slack_h, r.job_id),
    )
    ordered = [*late, *at_risk]
    if include_on_time:
        on_time = sorted(
            (r for r in j_results if r.status == config.STATUS_ON_TIME),
            key=lambda r: r.job_id,
        )
        ordered.extend(on_time)

    return [
        JobExplanation(
            job_id=r.job_id,
            status=r.status,
            headline=_job_headline(r),
            details=_job_details(
                r,
                work_by_job.get(r.job_id, 0.0),
                waits_by_job.get(r.job_id, []),
                summary,
                t_loads,
            ),
        )
        for r in ordered
    ]


def _format_job_change_line(jc: JobChange) -> str:
    """Format one delayed-job comparison line."""
    if jc.baseline_status == jc.revised_status:
        status_part = f"(status stays {jc.baseline_status})"
    else:
        status_part = f"(status: {jc.baseline_status} to {jc.revised_status})"
    return (
        f"{jc.job_id}: +{jc.delay_h:.1f}h, finishes at hour "
        f"{jc.revised_finish_h:.1f} instead of {jc.baseline_finish_h:.1f} "
        f"{status_part}."
    )


def explain_impact(impact: DisruptionImpact) -> ImpactExplanation:
    """Generate a plain-language summary and impact lines for a breakdown."""
    bd = impact.breakdown
    if impact.replanned_op_count == 0:
        summary = (
            f"{bd.machine_id} is down from working hour {bd.start_h:.1f} to "
            f"{bd.end_h:.1f} ({bd.duration_h:.1f}h), but no work was affected, "
            f"so the plan is unchanged."
        )
        return ImpactExplanation(
            summary=summary,
            lines=("No job is delayed by this breakdown.",),
        )

    summary = (
        f"{bd.machine_id} is down from working hour {bd.start_h:.1f} to "
        f"{bd.end_h:.1f} ({bd.duration_h:.1f}h). "
        f"{impact.replanned_op_count} operation(s) were re-planned."
    )
    if impact.lost_work_h > config.EPSILON:
        summary += f" {impact.lost_work_h:.1f}h of work in progress was lost."

    changes_by_id = {jc.job_id: jc for jc in impact.job_changes}
    lines: list[str] = []

    if impact.delayed_jobs:
        top_id = impact.delayed_jobs[0]
        top_delay = changes_by_id[top_id].delay_h
        lines.append(
            f"{len(impact.delayed_jobs)} job(s) are delayed; the largest delay "
            f"is {top_id} (+{top_delay:.1f}h)."
        )
    else:
        lines.append("No job is delayed by this breakdown.")

    if impact.newly_late:
        lines.append(f"Newly late: {', '.join(impact.newly_late)}.")
    if impact.no_longer_late:
        lines.append(f"Back on time: {', '.join(impact.no_longer_late)}.")

    b = impact.before
    a = impact.after
    lines.append(
        f"On-time jobs went from {b.on_time_pct:.1f}% to {a.on_time_pct:.1f}%; "
        f"total lateness from {b.total_tardiness_h:.1f}h to "
        f"{a.total_tardiness_h:.1f}h; the plan now finishes at working hour "
        f"{a.makespan_h:.1f} instead of {b.makespan_h:.1f}."
    )

    listed = impact.delayed_jobs[: config.MAX_LISTED_JOBS]
    for jid in listed:
        lines.append(_format_job_change_line(changes_by_id[jid]))

    remaining = len(impact.delayed_jobs) - len(listed)
    if remaining > 0:
        lines.append(f"and {remaining} more delayed job(s).")

    return ImpactExplanation(summary=summary, lines=tuple(lines))
