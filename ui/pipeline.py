"""Pure scheduling pipeline connecting ProblemData to Rule Advisor outputs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

import config
from scheduler import advisor, disruption, engine, explain, metrics, working_calendar
from scheduler.models import Breakdown, ProblemData


@dataclass(frozen=True)
class Analysis:
    """Evaluated schedules and recommendation for a problem and plan start."""

    plan_start: date
    deadlines: dict[str, float]
    results: list[advisor.RuleResult]
    recommendation: advisor.Recommendation


def run_analysis(problem: ProblemData, plan_start: date) -> Analysis:
    """Roll plan_start to a working day, evaluate all rules, and recommend the best."""
    rolled_start = working_calendar.next_working_day(plan_start)
    deadlines = engine.deadlines_for(problem, rolled_start)
    results = advisor.compare_rules(problem, deadlines)
    recommendation = advisor.recommend(results)
    return Analysis(
        plan_start=rolled_start,
        deadlines=deadlines,
        results=results,
        recommendation=recommendation,
    )


def select_result(analysis: Analysis, choice: str) -> advisor.RuleResult:
    """Return the RuleResult matching Recommended or a specific rule name."""
    if choice == config.RECOMMENDED_CHOICE:
        target = analysis.recommendation.best_rule
    elif choice in config.RULE_NAMES:
        target = choice
    else:
        raise ValueError(
            f"Unknown rule choice '{choice}'. Expected '{config.RECOMMENDED_CHOICE}' "
            f"or one of: {', '.join(config.RULE_NAMES)}."
        )

    for result in analysis.results:
        if result.rule_name == target:
            return result
    raise ValueError(f"Rule '{target}' not found in analysis results.")


@dataclass(frozen=True)
class Simulation:
    """Complete breakdown simulation results across all dispatching rules."""

    breakdown: Breakdown
    baseline: advisor.RuleResult
    revised: advisor.RuleResult
    impact: disruption.DisruptionImpact
    explanation: explain.ImpactExplanation
    alternatives: list[advisor.RuleResult]
    recommendation: advisor.Recommendation


def default_breakdown(problem: ProblemData, result: advisor.RuleResult) -> Breakdown:
    """Choose the busiest machine and a default start/duration for a breakdown."""
    loads = metrics.machine_loads(problem, result.schedule)
    busiest = min(loads, key=lambda m: (-m.busy_h, m.machine_id))
    step = config.BREAKDOWN_STEP_H
    start_h = round(
        round(
            config.DEFAULT_BREAKDOWN_START_FRACTION
            * result.schedule.makespan_h
            / step
        )
        * step,
        config.TIME_PRECISION,
    )
    return Breakdown(
        machine_id=busiest.machine_id,
        start_h=start_h,
        duration_h=config.DEFAULT_BREAKDOWN_DURATION_H,
    )


def simulate(
    problem: ProblemData,
    baseline: advisor.RuleResult,
    deadlines: Mapping[str, float],
    breakdown: Breakdown,
) -> Simulation:
    """Simulate a breakdown, re-plan across all rules, and assess impact."""
    disruption.validate_breakdown(problem, breakdown)
    alternatives = disruption.replan_all_rules(
        problem, baseline.schedule, breakdown, deadlines
    )
    revised = next(r for r in alternatives if r.rule_name == baseline.rule_name)
    impact = disruption.assess_impact(
        problem, baseline.schedule, revised.schedule, deadlines, breakdown
    )
    explanation = explain.explain_impact(impact)
    recommendation = advisor.recommend(alternatives)
    return Simulation(
        breakdown=breakdown,
        baseline=baseline,
        revised=revised,
        impact=impact,
        explanation=explanation,
        alternatives=alternatives,
        recommendation=recommendation,
    )
