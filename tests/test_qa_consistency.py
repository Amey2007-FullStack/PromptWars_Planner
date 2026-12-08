from datetime import date

import config
from scheduler import advisor, disruption, engine, insights, metrics
from scheduler.models import Breakdown
from ui import charts, frames, pipeline
from utils.io import build_problem_data, load_sample_frames
from utils.validation import validate_all


def _sample_problem_and_analysis():
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    plan_start = date.fromisoformat(config.SAMPLE_PLAN_START)
    analysis = pipeline.run_analysis(problem, plan_start)
    return problem, analysis


def test_qa_cross_tab_consistency_all_rules() -> None:
    problem, analysis = _sample_problem_and_analysis()
    machine_ids = sorted(m.machine_id for m in problem.machines)
    total_planned_h = sum(op.duration_hours for op in problem.operations)

    for res in analysis.results:
        records = engine.schedule_to_records(res.schedule, analysis.plan_start)
        sched_df = frames.schedule_frame(records)
        assert len(sched_df) == 44

        job_status = {r.job_id: r.status for r in res.job_results}
        fig = charts.build_gantt(records, job_status, machine_ids, analysis.plan_start)
        assert sum(len(t.x) for t in fig.data) == 44

        jobs_df = frames.jobs_frame(problem, res.job_results)
        assert len(jobs_df) == 12
        assert (jobs_df["Status"] == config.STATUS_LATE).sum() == res.metrics.late_count
        assert (jobs_df["Status"] == config.STATUS_AT_RISK).sum() == res.metrics.at_risk_count
        assert (jobs_df["Status"] != config.STATUS_LATE).sum() == res.metrics.met_deadline_count

        mach_df = frames.machines_frame(metrics.machine_loads(problem, res.schedule))
        assert len(mach_df) == 7
        assert round(float(mach_df["Busy (h)"].sum()), 1) == round(total_planned_h, 1)

        comp_rows = advisor.comparison_rows(analysis.results, analysis.recommendation)
        comp_df = frames.comparison_frame(comp_rows)
        assert list(comp_df["Rule"]) == [r["rule"] for r in comp_rows]


def test_qa_breakdown_and_summary_consistency() -> None:
    problem, analysis = _sample_problem_and_analysis()
    machine_ids = sorted(m.machine_id for m in problem.machines)
    cr = pipeline.select_result(analysis, config.RECOMMENDED_CHOICE)
    bd = pipeline.default_breakdown(problem, cr)
    sim = pipeline.simulate(problem, cr, analysis.deadlines, bd)

    b, a = sim.impact.before, sim.impact.after
    assert round(a.on_time_pct - b.on_time_pct, 1) == round(sim.impact.after.on_time_pct - sim.impact.before.on_time_pct, 1)
    assert a.late_count - b.late_count == sim.impact.after.late_count - sim.impact.before.late_count

    after_records = engine.schedule_to_records(sim.revised.schedule, analysis.plan_start)
    after_status = {r.job_id: r.status for r in sim.revised.job_results}
    fig_after = charts.build_gantt(
        after_records,
        after_status,
        machine_ids,
        analysis.plan_start,
        outage=(bd.machine_id, bd.start_h, bd.end_h),
    )
    assert sum(len(t.x) for t in fig_after.data[:-1]) == 44
    assert len(fig_after.data[-1].x) == 1

    chg_df = frames.changes_frame(sim.impact)
    assert len(chg_df) == len(sim.impact.job_changes) == 12

    # Breakdown after all work is done
    after_bd = Breakdown(bd.machine_id, cr.metrics.makespan_h + 1.0, 4.0)
    after_sim = pipeline.simulate(problem, cr, analysis.deadlines, after_bd)
    assert after_sim.impact.replanned_op_count == 0
    assert after_sim.revised.schedule.operations == cr.schedule.operations

    # Summary consistency and rule change
    sum_cr = insights.build_summary(
        problem, cr, analysis.results, analysis.recommendation, analysis.deadlines, sim.impact
    )
    spt = pipeline.select_result(analysis, "SPT")
    sum_spt = insights.build_summary(
        problem, spt, analysis.results, analysis.recommendation, analysis.deadlines, sim.impact
    )
    assert sum_cr != sum_spt
    txt = frames.summary_text(sum_cr)
    for sec in sum_cr.sections:
        assert sec.title in txt
        for pt in sec.points:
            assert pt in txt

    # Idempotence (3x)
    assert (
        pipeline.run_analysis(problem, analysis.plan_start)
        == pipeline.run_analysis(problem, analysis.plan_start)
        == pipeline.run_analysis(problem, analysis.plan_start)
    )
