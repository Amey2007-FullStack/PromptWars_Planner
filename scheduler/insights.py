"""Plain-language executive summary derived strictly from computed schedule results."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import config
from scheduler import advisor, disruption, metrics
from scheduler.models import ProblemData


@dataclass(frozen=True)
class SummarySection:
    """One titled section of the plain-language plan summary."""

    title: str
    points: tuple[str, ...]


@dataclass(frozen=True)
class PlanSummary:
    """Complete six-section plain-language summary of a schedule."""

    sections: tuple[SummarySection, ...]


def _rank_key(result: advisor.RuleResult) -> tuple[int, float, float]:
    return (
        result.metrics.late_count,
        result.metrics.total_tardiness_h,
        result.metrics.makespan_h,
    )


def _job_work_hours(problem: ProblemData) -> dict[str, float]:
    work: dict[str, float] = {}
    for op in problem.operations:
        work[op.job_id] = work.get(op.job_id, 0.0) + op.duration_hours
    return work


def _section_big_picture(
    selected: advisor.RuleResult,
    recommendation: advisor.Recommendation,
) -> SummarySection:
    m = selected.metrics
    n, late, risk = m.job_count, m.late_count, m.at_risk_count
    points: list[str] = []

    if late == 0 and risk == 0:
        points.append(
            f"All {n} job(s) are on track to be delivered on time, "
            "with a comfortable margin."
        )
    elif late == 0:
        points.append(
            f"All {n} job(s) can be delivered on time, "
            f"but {risk} of them have very little spare time."
        )
    else:
        points.append(
            f"{late} of {n} job(s) will be delivered late, "
            f"and {risk} more job(s) are close to their deadline."
        )

    rule = selected.rule_name
    plain = config.RULE_PLAIN[rule]
    if rule == recommendation.best_rule:
        points.append(
            f"This plan uses {rule} ({plain}), "
            "the method the app recommends for this data."
        )
    else:
        best = recommendation.best_rule
        best_plain = config.RULE_PLAIN[best]
        points.append(
            f"This plan uses {rule} ({plain}); "
            f"the app recommends {best} ({best_plain}) for this data."
        )

    points.append(f"All work is finished after {m.makespan_h:.1f} working hours.")
    return SummarySection(title=config.SUMMARY_TITLES[0], points=tuple(points))


def _section_what_data_shows(
    selected: advisor.RuleResult,
    m_loads: list[metrics.MachineLoad],
) -> SummarySection:
    m = selected.metrics
    late, risk = m.late_count, m.at_risk_count
    points: list[str] = []

    if late == 0 and risk == 0:
        points.append("No job is late or close to its deadline.")

    late_jobs = sorted(
        (r for r in selected.job_results if r.status == config.STATUS_LATE),
        key=lambda r: (-r.tardiness_h, r.job_id),
    )
    for r in late_jobs[: config.MAX_LISTED_JOBS]:
        points.append(f"{r.job_id} ({r.customer}) is late by {r.tardiness_h:.1f}h.")
    if len(late_jobs) > config.MAX_LISTED_JOBS:
        points.append(
            f"and {len(late_jobs) - config.MAX_LISTED_JOBS} more late job(s)."
        )

    risk_jobs = sorted(
        (r for r in selected.job_results if r.status == config.STATUS_AT_RISK),
        key=lambda r: (r.slack_h, r.job_id),
    )
    if risk_jobs:
        ids = ", ".join(r.job_id for r in risk_jobs[: config.MAX_LISTED_JOBS])
        points.append(
            f"Close to the deadline (less than {config.AT_RISK_BUFFER_HOURS:.1f}h "
            f"to spare): {ids}."
        )

    busiest = min(m_loads, key=lambda x: (-x.utilization, x.machine_id))
    points.append(
        f"The busiest machine is {busiest.machine_id} ({busiest.machine_type}), "
        f"working {busiest.utilization * 100.0:.0f}% of the time."
    )

    if len(m_loads) > 1:
        least = min(m_loads, key=lambda x: (x.utilization, x.machine_id))
        if least.machine_id != busiest.machine_id:
            points.append(
                f"The least used machine is {least.machine_id} ({least.machine_type}), "
                f"working {least.utilization * 100.0:.0f}% of the time."
            )

    return SummarySection(title=config.SUMMARY_TITLES[1], points=tuple(points))


def _section_why(
    selected: advisor.RuleResult,
    t_loads: list[metrics.TypeLoad],
    overdue_ids: list[str],
    impossible_ids: list[str],
) -> SummarySection:
    points: list[str] = []
    btype = selected.metrics.bottleneck_type
    if btype is not None:
        tload = next(t for t in t_loads if t.machine_type == btype)
        points.append(
            f"{btype} is the bottleneck: jobs spent {tload.total_wait_h:.1f}h in total "
            f"waiting for {btype} machines, which were busy "
            f"{tload.utilization * 100.0:.0f}% of the time."
        )
    else:
        points.append(
            "No machine type caused queueing: jobs did not have to wait for machines."
        )

    if overdue_ids:
        points.append(
            f"{', '.join(overdue_ids)} were already past due when the plan starts."
        )
    if impossible_ids:
        points.append(
            f"{', '.join(impossible_ids)} cannot finish on time even with no waiting: "
            f"their work alone is longer than the time available."
        )
    return SummarySection(title=config.SUMMARY_TITLES[2], points=tuple(points))


def _section_risks(
    selected: advisor.RuleResult,
    single_heavy: list[metrics.TypeLoad],
    impact: disruption.DisruptionImpact | None,
) -> SummarySection:
    points: list[str] = []
    if impact is not None:
        bd = impact.breakdown
        if len(impact.delayed_jobs) == 0:
            points.append(
                f"Example risk: if {bd.machine_id} stops for {bd.duration_h:.1f}h "
                f"starting at working hour {bd.start_h:.1f}, no job would be delayed."
            )
        else:
            points.append(
                f"Example risk: if {bd.machine_id} stops for {bd.duration_h:.1f}h "
                f"starting at working hour {bd.start_h:.1f}, "
                f"{len(impact.delayed_jobs)} job(s) would be delayed and on-time "
                f"jobs would change from {impact.before.on_time_pct:.1f}% to "
                f"{impact.after.on_time_pct:.1f}%."
            )

    for t in single_heavy:
        points.append(
            f"{t.machine_type} has only one machine and is busy "
            f"{t.utilization * 100.0:.0f}% of the time, so any breakdown there "
            "will delay jobs directly."
        )

    risk = selected.metrics.at_risk_count
    if risk > 0:
        points.append(
            f"{risk} job(s) have almost no spare time, so a small delay "
            f"(a late material delivery or a short stoppage) could make them late."
        )

    if not points:
        points.append("No major risks were found in this data.")

    return SummarySection(title=config.SUMMARY_TITLES[3], points=tuple(points))


def _section_actions(
    selected: advisor.RuleResult,
    results: list[advisor.RuleResult],
    recommendation: advisor.Recommendation,
    overdue_ids: list[str],
    impossible_ids: list[str],
    single_heavy: list[metrics.TypeLoad],
) -> SummarySection:
    m = selected.metrics
    n = m.job_count
    points: list[str] = []

    if m.late_count > 0 and m.bottleneck_type is not None:
        btype = m.bottleneck_type
        points.append(
            f"Add capacity on {btype}: use overtime, another shift or an extra "
            f"machine, or move work that does not need {btype} elsewhere."
        )

    if selected.rule_name != recommendation.best_rule:
        best_res = next(r for r in results if r.rule_name == recommendation.best_rule)
        points.append(
            f"Switch to {best_res.rule_name}: it gives "
            f"{best_res.metrics.met_deadline_count}/{n} on-time jobs versus "
            f"{m.met_deadline_count}/{n} for the current plan."
        )

    impossible_union = sorted(set(overdue_ids) | set(impossible_ids))
    if impossible_union:
        points.append(
            f"Agree a new delivery date with the customers of "
            f"{', '.join(impossible_union)}: their work cannot fit before the "
            "current deadline."
        )

    risk_jobs = sorted(
        (r for r in selected.job_results if r.status == config.STATUS_AT_RISK),
        key=lambda r: (r.slack_h, r.job_id),
    )
    if risk_jobs:
        top_ids = ", ".join(r.job_id for r in risk_jobs[:3])
        points.append(
            f"Keep a close eye on {top_ids}; these jobs have the least spare time."
        )

    for t in single_heavy:
        points.append(
            f"Prepare a backup plan for {t.machine_type} (it has only one machine): "
            f"arrange a quick repair or an alternative machine."
        )

    if not points:
        points.append(
            "No action is needed. Re-check the plan whenever jobs or machines change."
        )

    return SummarySection(title=config.SUMMARY_TITLES[4], points=tuple(points))


def _section_compare_methods(
    results: list[advisor.RuleResult],
    recommendation: advisor.Recommendation,
) -> SummarySection:
    if len(results) == 1:
        point = "Only one method was evaluated."
    elif len({_rank_key(r) for r in results}) == 1:
        point = (
            f"All {len(results)} methods give the same result on this data, "
            f"so the choice of method does not matter here."
        )
    else:
        by_name = {r.rule_name: r for r in results}
        best = by_name[recommendation.ranking[0]]
        worst = by_name[recommendation.ranking[-1]]
        n = best.metrics.job_count
        point = (
            f"Best method: {best.rule_name} "
            f"({best.metrics.met_deadline_count}/{n} jobs on time, "
            f"{best.metrics.total_tardiness_h:.1f}h total lateness). "
            f"Weakest method: {worst.rule_name} "
            f"({worst.metrics.met_deadline_count}/{n} jobs on time, "
            f"{worst.metrics.total_tardiness_h:.1f}h total lateness)."
        )
    return SummarySection(title=config.SUMMARY_TITLES[5], points=(point,))


def build_summary(
    problem: ProblemData,
    selected: advisor.RuleResult,
    results: list[advisor.RuleResult],
    recommendation: advisor.Recommendation,
    deadlines: Mapping[str, float],
    impact: disruption.DisruptionImpact | None = None,
) -> PlanSummary:
    """Build a six-section plain-language summary from computed schedule results."""
    del deadlines
    if not results:
        raise ValueError("results must not be empty.")
    if selected.rule_name not in {r.rule_name for r in results}:
        raise ValueError(f"Selected rule '{selected.rule_name}' is not in results.")

    m_loads = metrics.machine_loads(problem, selected.schedule)
    t_loads = metrics.type_loads(problem, selected.schedule)
    work_by_job = _job_work_hours(problem)

    overdue_ids = sorted(r.job_id for r in selected.job_results if r.deadline_h <= 0)
    impossible_ids = sorted(
        r.job_id
        for r in selected.job_results
        if r.deadline_h > 0
        and work_by_job.get(r.job_id, 0.0) > r.deadline_h + config.EPSILON
    )
    single_heavy = sorted(
        (
            t
            for t in t_loads
            if t.machine_count == 1 and t.utilization > config.HIGH_UTILIZATION
        ),
        key=lambda t: t.machine_type,
    )

    sections = (
        _section_big_picture(selected, recommendation),
        _section_what_data_shows(selected, m_loads),
        _section_why(selected, t_loads, overdue_ids, impossible_ids),
        _section_risks(selected, single_heavy, impact),
        _section_actions(
            selected, results, recommendation, overdue_ids, impossible_ids, single_heavy
        ),
        _section_compare_methods(results, recommendation),
    )
    return PlanSummary(sections=sections)
