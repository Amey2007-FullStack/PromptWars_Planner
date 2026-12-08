from datetime import date

import plotly.graph_objects as go
import pytest

import config
from scheduler import engine
from scheduler.models import Job, Machine, Operation, ProblemData
from ui import charts, pipeline
from utils.io import build_problem_data, load_sample_frames
from utils.validation import validate_all


def test_build_gantt_on_sample_data() -> None:
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    plan_start = date.fromisoformat(config.SAMPLE_PLAN_START)

    analysis = pipeline.run_analysis(problem, plan_start)
    first = analysis.results[0]
    records = engine.schedule_to_records(first.schedule, analysis.plan_start)
    job_status = {r.job_id: r.status for r in first.job_results}
    machine_ids = sorted(m.machine_id for m in problem.machines)

    fig = charts.build_gantt(records, job_status, machine_ids, analysis.plan_start)
    assert isinstance(fig, go.Figure)
    assert sum(len(trace.x) for trace in fig.data) == 44

    trace_names = [trace.name for trace in fig.data]
    assert set(trace_names).issubset(set(config.STATUS_ORDER))
    order_idx = [config.STATUS_ORDER.index(name) for name in trace_names]
    assert order_idx == sorted(order_idx)

    assert list(fig.layout.yaxis.categoryarray) == machine_ids
    assert all(val % config.HOURS_PER_DAY == 0 for val in fig.layout.xaxis.tickvals)
    for trace in fig.data:
        assert trace.marker.color == config.STATUS_COLORS[trace.name]
    assert fig.layout.height >= config.GANTT_MIN_HEIGHT_PX

    first_hover = fig.data[0].hovertemplate
    assert "Status" in first_hover
    assert len(fig.data[0].customdata[0][0]) > 0


def test_build_gantt_empty_and_single_status() -> None:
    with pytest.raises(ValueError):
        charts.build_gantt([], {}, ["CUT-1"], date(2026, 12, 9))

    problem = ProblemData(
        jobs=(Job("J1", "Acme", "Part", 1, date(2026, 12, 15)),),
        operations=(Operation("J1", 1, "Cutting", 2.0),),
        machines=(Machine("CUT-1", "Cutting"),),
    )
    plan_start = date(2026, 12, 9)
    sched = engine.build_schedule(problem, "EDD", engine.deadlines_for(problem, plan_start))
    records = engine.schedule_to_records(sched, plan_start)
    fig = charts.build_gantt(records, {"J1": config.STATUS_ON_TIME}, ["CUT-1"], plan_start)
    assert len(fig.data) == 1
    assert fig.data[0].name == config.STATUS_ON_TIME


def test_gantt_summary_captions() -> None:
    from ui.views import _gantt_summary_caption
    from scheduler.models import Breakdown

    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    analysis = pipeline.run_analysis(problem, date.fromisoformat(config.SAMPLE_PLAN_START))
    best = pipeline.select_result(analysis, config.RECOMMENDED_CHOICE)

    cap = _gantt_summary_caption(best, len(problem.machines))
    assert "44 operations" in cap and "7 machines" in cap
    assert f"{best.metrics.late_count} late" in cap

    bd = Breakdown("WELD-1", 10.0, 8.0)
    cap_out = _gantt_summary_caption(best, len(problem.machines), bd)
    assert "WELD-1" in cap_out and "8.0h" in cap_out and "10.0" in cap_out
