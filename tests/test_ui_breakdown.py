from datetime import date

import pytest

import config
from scheduler import advisor, disruption, engine
from scheduler.models import Breakdown, Job, Machine, Operation, ProblemData
from ui import charts, frames, pipeline
from utils.io import build_problem_data, load_sample_frames
from utils.validation import validate_all


def _d1_problem() -> tuple[ProblemData, dict[str, float]]:
    dummy_due = date(2026, 12, 15)
    problem = ProblemData(
        jobs=(
            Job("J1", "Acme", "Widget", 2, dummy_due),
            Job("J2", "Acme", "Widget", 2, dummy_due),
            Job("J3", "Acme", "Widget", 2, dummy_due),
        ),
        operations=(
            Operation("J1", 1, "Cutting", 2.0),
            Operation("J1", 2, "Welding", 3.0),
            Operation("J2", 1, "Cutting", 1.0),
            Operation("J2", 2, "Welding", 2.0),
            Operation("J3", 1, "Cutting", 3.0),
            Operation("J3", 2, "Welding", 1.0),
        ),
        machines=(
            Machine("CUT-1", "Cutting"),
            Machine("WELD-1", "Welding"),
        ),
    )
    return problem, {"J1": 6.0, "J2": 5.0, "J3": 12.0}


def test_pipeline_d1_hand_verified() -> None:
    problem, deadlines = _d1_problem()
    baseline = advisor.compare_rules(problem, deadlines, rule_names=["EDD"])[0]

    assert pipeline.default_breakdown(problem, baseline) == Breakdown("CUT-1", 2.0, 8.0)

    sim = pipeline.simulate(problem, baseline, deadlines, Breakdown("WELD-1", 3.0, 2.0))
    assert sim.explanation.summary == (
        "WELD-1 is down from working hour 3.0 to 5.0 (2.0h). 3 operation(s) were re-planned."
    )
    assert sim.impact.newly_late == ("J1",)
    assert sim.revised.metrics.makespan_h == 9.0
    assert [r.rule_name for r in sim.alternatives] == list(config.RULE_NAMES)
    assert sim.revised == next(r for r in sim.alternatives if r.rule_name == "EDD")

    best_key = min(
        (r.metrics.late_count, r.metrics.total_tardiness_h, r.metrics.makespan_h)
        for r in sim.alternatives
    )
    best_m = next(
        r.metrics for r in sim.alternatives if r.rule_name == sim.recommendation.best_rule
    )
    assert (best_m.late_count, best_m.total_tardiness_h, best_m.makespan_h) == best_key

    df_all = frames.changes_frame(sim.impact)
    assert list(df_all.columns) == [
        "Job",
        "Baseline finish (h)",
        "Revised finish (h)",
        "Delay (h)",
        "Status before",
        "Status after",
    ]
    assert list(df_all["Job"]) == ["J1", "J3", "J2"]
    assert list(df_all["Delay (h)"]) == [2.0, 2.0, 0.0]

    df_aff = frames.changes_frame(sim.impact, only_affected=True)
    assert list(df_aff["Job"]) == ["J1", "J3"]


def test_pipeline_simulate_errors() -> None:
    problem, deadlines = _d1_problem()
    baseline = advisor.compare_rules(problem, deadlines, rule_names=["EDD"])[0]
    with pytest.raises(ValueError):
        pipeline.simulate(problem, baseline, deadlines, Breakdown("NOPE", 1.0, 2.0))
    with pytest.raises(ValueError):
        pipeline.simulate(problem, baseline, deadlines, Breakdown("WELD-1", -1.0, 2.0))
    with pytest.raises(ValueError):
        pipeline.simulate(problem, baseline, deadlines, Breakdown("WELD-1", 1.0, 0.0))


def test_gantt_with_outage() -> None:
    problem, deadlines = _d1_problem()
    plan_start = date(2026, 12, 9)
    sched = engine.build_schedule(problem, "EDD", deadlines)
    records = engine.schedule_to_records(sched, plan_start)
    statuses = {"J1": config.STATUS_ON_TIME, "J2": config.STATUS_ON_TIME, "J3": config.STATUS_ON_TIME}
    machine_ids = ["CUT-1", "WELD-1"]

    fig_no_out = charts.build_gantt(records, statuses, machine_ids, plan_start)
    assert all(t.name != config.DOWNTIME_LABEL for t in fig_no_out.data)

    fig = charts.build_gantt(
        records, statuses, machine_ids, plan_start, outage=("WELD-1", 3.0, 5.0)
    )
    assert fig.data[-1].name == config.DOWNTIME_LABEL
    assert list(fig.data[-1].y) == ["WELD-1"]
    assert list(fig.data[-1].base) == [3.0]
    assert list(fig.data[-1].x) == [2.0]
    assert sum(len(t.x) for t in fig.data[:-1]) == len(records)

    fig_late = charts.build_gantt(
        records, statuses, machine_ids, plan_start, outage=("WELD-1", 10.0, 20.0)
    )
    assert fig_late.layout.xaxis.range[1] >= 20.0

    with pytest.raises(ValueError):
        charts.build_gantt(records, statuses, machine_ids, plan_start, outage=("NOPE", 1.0, 2.0))
    with pytest.raises(ValueError):
        charts.build_gantt(records, statuses, machine_ids, plan_start, outage=("WELD-1", 5.0, 5.0))


def test_breakdown_invariants_on_sample_data() -> None:
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    plan_start = date.fromisoformat(config.SAMPLE_PLAN_START)
    analysis = pipeline.run_analysis(problem, plan_start)
    machine_ids = sorted(m.machine_id for m in problem.machines)
    eps = config.EPSILON

    for base_res in analysis.results:
        def_bd = pipeline.default_breakdown(problem, base_res)
        assert def_bd.machine_id in machine_ids
        assert 0.0 <= def_bd.start_h <= base_res.metrics.makespan_h
        assert round(def_bd.start_h / config.BREAKDOWN_STEP_H, 6).is_integer()
        disruption.validate_breakdown(problem, def_bd)

        for bd in (
            Breakdown("WELD-1", 6.0, 8.0),
            Breakdown("CUT-1", 3.0, 4.0),
            def_bd,
        ):
            sim1 = pipeline.simulate(problem, base_res, analysis.deadlines, bd)
            sim2 = pipeline.simulate(problem, base_res, analysis.deadlines, bd)
            assert sim1.impact == sim2.impact
            assert sim1.alternatives == sim2.alternatives
            assert len(sim1.revised.schedule.operations) == 44
            assert len(frames.changes_frame(sim1.impact)) == 12
            assert len(sim1.explanation.summary) > 0

            records = engine.schedule_to_records(sim1.revised.schedule, analysis.plan_start)
            for rec in records:
                if rec["machine_id"] == bd.machine_id:
                    assert rec["end_h"] <= bd.start_h + eps or rec["start_h"] >= bd.end_h - eps

            statuses = {r.job_id: r.status for r in sim1.revised.job_results}
            fig = charts.build_gantt(
                records,
                statuses,
                machine_ids,
                analysis.plan_start,
                outage=(bd.machine_id, bd.start_h, bd.end_h),
            )
            assert sum(len(t.x) for t in fig.data[:-1]) == 44
            assert len(fig.data[-1].x) == 1
