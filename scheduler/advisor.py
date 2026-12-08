"""Rule Advisor for comparing dispatching rules and recommending the best option."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import config
from scheduler.engine import build_schedule
from scheduler.metrics import JobResult, ScheduleMetrics, job_results, summarize
from scheduler.models import ProblemData, Schedule


@dataclass(frozen=True)
class RuleResult:
    """Complete evaluation of one dispatching rule on a problem."""

    rule_name: str
    schedule: Schedule
    metrics: ScheduleMetrics
    job_results: tuple[JobResult, ...]


@dataclass(frozen=True)
class Recommendation:
    """Rule Advisor ranking and plain-language recommendation."""

    best_rule: str
    ranking: tuple[str, ...]
    reason: str


def _rank_key(result: RuleResult) -> tuple[int, float, float]:
    """Return lexicographical ranking key (lower is better)."""
    return (
        result.metrics.late_count,
        result.metrics.total_tardiness_h,
        result.metrics.makespan_h,
    )


def compare_rules(
    problem: ProblemData,
    deadlines: Mapping[str, float],
    rule_names: Sequence[str] | None = None,
) -> list[RuleResult]:
    """Run and evaluate each dispatching rule in the given order."""
    names = list(config.RULE_NAMES) if rule_names is None else list(rule_names)
    if not names:
        raise ValueError("rule_names must not be empty.")

    results: list[RuleResult] = []
    for name in names:
        if name not in config.RULE_NAMES:
            raise ValueError(
                f"Unknown rule '{name}'. Expected one of: "
                f"{', '.join(config.RULE_NAMES)}."
            )
        schedule = build_schedule(problem, name, deadlines)
        metrics = summarize(problem, schedule, deadlines)
        j_res = tuple(job_results(problem, schedule, deadlines))
        results.append(
            RuleResult(
                rule_name=name,
                schedule=schedule,
                metrics=metrics,
                job_results=j_res,
            )
        )
    return results


def recommend(results: list[RuleResult]) -> Recommendation:
    """Rank evaluated rules and generate a one-line recommendation reason."""
    if not results:
        raise ValueError("results must not be empty.")

    ranked = sorted(results, key=_rank_key)
    ranking = tuple(r.rule_name for r in ranked)
    best = ranked[0]

    if len(ranked) == 1:
        reason = "Only one rule was evaluated."
    elif len({_rank_key(r) for r in ranked}) == 1:
        reason = (
            f"All rules give the same result on this data "
            f"({best.metrics.late_count} late job(s), "
            f"{best.metrics.total_tardiness_h:.1f}h total lateness), "
            f"so {best.rule_name} is shown first by default."
        )
    else:
        worst = ranked[-1]
        n = best.metrics.job_count
        reason = (
            f"{best.rule_name} is recommended: "
            f"{best.metrics.met_deadline_count}/{n} jobs on time "
            f"({best.metrics.on_time_pct:.1f}%) and "
            f"{best.metrics.total_tardiness_h:.1f}h total lateness, "
            f"versus {worst.metrics.met_deadline_count}/{n} jobs on time "
            f"({worst.metrics.on_time_pct:.1f}%) and "
            f"{worst.metrics.total_tardiness_h:.1f}h total lateness "
            f"for {worst.rule_name}."
        )
        if len(ranked) >= 3:
            runner = ranked[1]
            reason += (
                f" Closest alternative: {runner.rule_name} "
                f"({runner.metrics.met_deadline_count}/{n} on time, "
                f"{runner.metrics.total_tardiness_h:.1f}h lateness)."
            )

    return Recommendation(best_rule=best.rule_name, ranking=ranking, reason=reason)


def comparison_rows(
    results: list[RuleResult],
    recommendation: Recommendation,
) -> list[dict[str, Any]]:
    """Format rule comparison results as table rows in ranking order."""
    by_name = {r.rule_name: r for r in results}
    rows: list[dict[str, Any]] = []
    for name in recommendation.ranking:
        r = by_name[name]
        rows.append(
            {
                "rule": r.rule_name,
                "jobs_on_time": r.metrics.met_deadline_count,
                "jobs_late": r.metrics.late_count,
                "on_time_pct": r.metrics.on_time_pct,
                "total_tardiness_h": r.metrics.total_tardiness_h,
                "makespan_h": r.metrics.makespan_h,
                "avg_utilization_pct": round(r.metrics.avg_utilization * 100.0, 1),
                "recommended": r.rule_name == recommendation.best_rule,
            }
        )
    return rows
