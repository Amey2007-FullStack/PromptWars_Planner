from datetime import date

import pytest

import config
from scheduler import advisor, engine, metrics
from ui import frames, pipeline
from utils.io import build_problem_data, load_sample_frames
from utils.validation import validate_all


def _sample_problem():
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    return build_problem_data(*res.cleaned)


def test_ui_frames_on_sample_data() -> None:
    problem = _sample_problem()
    plan_start = date.fromisoformat(config.SAMPLE_PLAN_START)
    analysis = pipeline.run_analysis(problem, plan_start)
    first = analysis.results[0]

    records = engine.schedule_to_records(first.schedule, analysis.plan_start)
    sched_df = frames.schedule_frame(records)
    assert len(sched_df) == 44
    assert list(sched_df.columns) == ["Job", "Operation", "Machine", "Type", "Start", "End", "Hours"]

    jobs_df = frames.jobs_frame(problem, first.job_results)
    assert len(jobs_df) == 12
    assert list(jobs_df.columns) == [
        "Job",
        "Customer",
        "Product",
        "Priority",
        "Due date",
        "Finishes (hour)",
        "Due by (hour)",
        "Slack (h)",
        "Late by (h)",
        "Status",
    ]
    assert set(jobs_df["Priority"]).issubset(set(config.PRIORITY_LABELS.values()))
    rank_map = {s: i for i, s in enumerate(config.STATUS_ORDER)}
    status_ranks = [rank_map[s] for s in jobs_df["Status"]]
    assert status_ranks == sorted(status_ranks)

    mach_df = frames.machines_frame(metrics.machine_loads(problem, first.schedule))
    assert len(mach_df) == 7
    assert list(mach_df.columns) == ["Machine", "Type", "Busy (h)", "Utilization (%)", "Operations"]
    assert ((mach_df["Utilization (%)"] >= 0) & (mach_df["Utilization (%)"] <= 100)).all()

    comp_rows = advisor.comparison_rows(analysis.results, analysis.recommendation)
    comp_df = frames.comparison_frame(comp_rows)
    assert len(comp_df) == 4
    assert list(comp_df.columns) == [
        "Rule",
        "Jobs on time",
        "Jobs late",
        "On time (%)",
        "Total lateness (h)",
        "Plan finishes (hour)",
        "Avg utilization (%)",
        "Recommended",
    ]
    rec_rows = comp_df[comp_df["Recommended"] == config.RECOMMENDED_CHOICE]
    assert len(rec_rows) == 1
    assert rec_rows.iloc[0]["Rule"] == analysis.recommendation.best_rule

    pj, po, pm = frames.problem_frames(problem)
    assert (len(pj), len(po), len(pm)) == (12, 44, 7)
    assert list(pj.columns) == config.REQUIRED_COLUMNS["jobs"]
    assert list(po.columns) == config.REQUIRED_COLUMNS["operations"]
    assert list(pm.columns) == config.REQUIRED_COLUMNS["machines"]


def test_pipeline_select_result_and_sunday_roll() -> None:
    problem = _sample_problem()
    analysis = pipeline.run_analysis(problem, date(2026, 12, 13))  # Sunday
    assert analysis.plan_start == date(2026, 12, 14)

    best = pipeline.select_result(analysis, config.RECOMMENDED_CHOICE)
    assert best.rule_name == analysis.recommendation.best_rule

    for rule in config.RULE_NAMES:
        assert pipeline.select_result(analysis, rule).rule_name == rule

    with pytest.raises(ValueError):
        pipeline.select_result(analysis, "INVALID")
