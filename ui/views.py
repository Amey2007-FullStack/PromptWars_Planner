"""Streamlit view components for ShopFloor Planner."""

from __future__ import annotations

from datetime import date

import streamlit as st

import config
from scheduler import advisor, engine, explain, insights, metrics, working_calendar
from scheduler.models import Breakdown, ProblemData
from ui import charts, frames, pipeline


def render_header() -> None:
    """Render page title, tagline, and a collapsed usage guide."""
    st.title(config.APP_TITLE)
    st.caption(config.APP_TAGLINE)
    with st.expander("How to use this app", expanded=False):
        st.markdown(
            "1. Choose the built-in sample data or upload your own `jobs.csv`, "
            "`operations.csv`, and `machines.csv` files in the sidebar.\n"
            "2. Set your plan start date.\n"
            "3. Inspect the **Schedule** tab for KPIs, Gantt chart, and loads.\n"
            "4. Compare rules in **Rule Advisor** or inspect orders in **Jobs**."
        )


def render_warnings(warnings: list[str]) -> None:
    """Render non-fatal validation warnings in a collapsed expander."""
    if not warnings:
        return
    with st.expander(f"Data warnings ({len(warnings)})", expanded=False):
        for w in warnings:
            st.markdown(f"- {w}")


def render_rule_choice(analysis: pipeline.Analysis) -> advisor.RuleResult:
    """Render the dispatching rule selector and return the chosen RuleResult."""
    options = [config.RECOMMENDED_CHOICE, *config.RULE_NAMES]
    best = analysis.recommendation.best_rule

    def _format(opt: str) -> str:
        if opt == config.RECOMMENDED_CHOICE:
            return f"{config.RECOMMENDED_CHOICE} ({best})"
        return config.RULE_LABELS[opt]

    choice = st.radio(
        "Schedule using",
        options=options,
        index=0,
        horizontal=True,
        format_func=_format,
        help="Choose which dispatching rule orders waiting jobs on free machines.",
        key="rule_choice",
    )
    return pipeline.select_result(analysis, choice)


def render_kpis(result: advisor.RuleResult, plan_start: date) -> None:
    """Render the six summary KPI metrics and the plain-language plan headline."""
    m = result.metrics
    finish_dt = working_calendar.to_datetime(m.makespan_h, plan_start, is_end=True)

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric(
        "On-time jobs", f"{m.met_deadline_count}/{m.job_count} ({m.on_time_pct:.1f}%)"
    )
    c2.metric("Late jobs", m.late_count)
    c3.metric("At-risk jobs", m.at_risk_count)
    c4.metric("Total lateness", f"{m.total_tardiness_h:.1f} h")
    c5.metric(
        "Plan finishes",
        finish_dt.strftime(config.DATETIME_FORMAT),
        help=f"Working hour {m.makespan_h:.1f} from plan start",
    )
    c6.metric("Machine utilization", f"{m.avg_utilization * 100.0:.0f}%")

    st.info(explain.plan_headline(m))


def _gantt_summary_caption(
    result: advisor.RuleResult,
    machine_count: int,
    breakdown: Breakdown | None = None,
) -> str:
    """Build a dynamic plain-text count summary for a Gantt chart."""
    m = result.metrics
    ops = len(result.schedule.operations)
    if breakdown is None:
        return config.GANTT_SUMMARY_TEMPLATE.format(
            ops=ops,
            machines=machine_count,
            late=m.late_count,
            risk=m.at_risk_count,
        )
    return config.GANTT_OUTAGE_SUMMARY_TEMPLATE.format(
        ops=ops,
        machines=machine_count,
        late=m.late_count,
        risk=m.at_risk_count,
        machine=breakdown.machine_id,
        duration=breakdown.duration_h,
        start=breakdown.start_h,
    )


def render_gantt(
    result: advisor.RuleResult,
    problem: ProblemData,
    plan_start: date,
    analysis: pipeline.Analysis,
) -> None:
    """Render the interactive Gantt chart with a caption and table alternative."""
    del plan_start
    st.subheader("Schedule (Gantt chart)")
    st.caption(
        "Bars represent operations and labels show job IDs. Status is indicated by "
        "both colour and bar pattern; dotted vertical lines mark working days. "
        "Hover over any bar for exact start/end times."
    )

    records = engine.schedule_to_records(result.schedule, analysis.plan_start)
    job_status = {r.job_id: r.status for r in result.job_results}
    machine_ids = sorted(m.machine_id for m in problem.machines)

    fig = charts.build_gantt(records, job_status, machine_ids, analysis.plan_start)
    st.plotly_chart(fig, width="stretch", key="gantt_schedule")
    st.caption(_gantt_summary_caption(result, len(machine_ids)))

    with st.expander("View schedule as a table", expanded=False):
        st.dataframe(frames.schedule_frame(records), hide_index=True, width="stretch")


def render_machine_load(result: advisor.RuleResult, problem: ProblemData) -> None:
    """Render the machine utilization table and bottleneck note."""
    st.subheader("Machine load")
    loads = metrics.machine_loads(problem, result.schedule)
    df = frames.machines_frame(loads)
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        column_config={
            "Utilization (%)": st.column_config.ProgressColumn(
                "Utilization (%)",
                min_value=0,
                max_value=100,
                format="%.0f%%",
            )
        },
    )
    if result.metrics.bottleneck_type is not None:
        st.caption(f"Bottleneck machine type: **{result.metrics.bottleneck_type}**.")
    else:
        st.caption("No machine type caused queueing in this schedule.")


def render_advisor(analysis: pipeline.Analysis) -> None:
    """Render the Rule Advisor recommendation, comparison table, and rule guide."""
    st.subheader("Rule Advisor")
    st.success(analysis.recommendation.reason)
    rows = advisor.comparison_rows(analysis.results, analysis.recommendation)
    st.dataframe(frames.comparison_frame(rows), hide_index=True, width="stretch")

    with st.expander("How the rules work", expanded=False):
        st.markdown(
            f"- **{config.RULE_LABELS['EDD']}:** Earliest due date first.\n"
            f"- **{config.RULE_LABELS['SPT']}:** Shortest waiting op first.\n"
            f"- **{config.RULE_LABELS['CR']}:** Lowest time-until-due / remaining work.\n"
            f"- **{config.RULE_LABELS['SMART']}:** Balances priority, slack, and work."
        )


def render_jobs(result: advisor.RuleResult, problem: ProblemData) -> None:
    """Render the filterable job status table."""
    st.subheader("Jobs")
    selected = st.multiselect(
        "Show statuses",
        options=list(config.STATUS_ORDER),
        default=list(config.STATUS_ORDER),
        help="Filter the table to show only jobs with the selected delivery statuses.",
        key="jobs_status_filter",
    )
    df = frames.jobs_frame(problem, result.job_results)
    filtered = df[df["Status"].isin(selected)]
    if filtered.empty:
        st.info("No jobs match the selected statuses.")
    else:
        st.dataframe(filtered, hide_index=True, width="stretch")


def render_data(problem: ProblemData) -> None:
    """Render the loaded jobs, operations, and machines tables in expanders."""
    jobs_df, ops_df, machines_df = frames.problem_frames(problem)
    with st.expander(f"Jobs ({len(jobs_df)})", expanded=False):
        st.dataframe(jobs_df, hide_index=True, width="stretch")
    with st.expander(f"Operations ({len(ops_df)})", expanded=False):
        st.dataframe(ops_df, hide_index=True, width="stretch")
    with st.expander(f"Machines ({len(machines_df)})", expanded=False):
        st.dataframe(machines_df, hide_index=True, width="stretch")


def render_explanations(
    result: advisor.RuleResult,
    problem: ProblemData,
    analysis: pipeline.Analysis,
) -> None:
    """Render plain-language explanations for late and at-risk jobs."""
    st.subheader("Why are jobs late or at risk?")
    include_on_time = st.checkbox(
        "Include on-time jobs",
        value=False,
        help="Also show explanations for jobs that comfortably meet their deadlines.",
    )
    explanations = explain.explain_jobs(
        problem,
        result.schedule,
        analysis.deadlines,
        include_on_time=include_on_time,
    )
    if not explanations:
        st.success("Every job finishes on time with comfortable slack.")
        return

    st.caption(explain.plan_headline(result.metrics))
    for idx, exp in enumerate(explanations):
        with st.expander(exp.headline, expanded=(idx < 3)):
            if exp.details:
                st.markdown("\n".join(f"- {line}" for line in exp.details))
            else:
                st.markdown("No issues.")


def _delta_color(diff: float, nonzero_color: str) -> str:
    """Return Streamlit metric delta_color, using 'off' when difference is zero."""
    if abs(diff) <= config.EPSILON:
        return "off"
    return nonzero_color


def _render_breakdown_controls(
    result: advisor.RuleResult,
    problem: ProblemData,
    analysis: pipeline.Analysis,
) -> Breakdown:
    """Render breakdown selection widgets and return a Breakdown instance."""
    machine_ids = sorted(m.machine_id for m in problem.machines)
    default_bd = pipeline.default_breakdown(problem, result)
    default_idx = machine_ids.index(default_bd.machine_id)

    max_start = max((r.metrics.makespan_h for r in analysis.results), default=0.0)
    max_start = max(float(max_start), config.BREAKDOWN_STEP_H)
    default_start = min(float(default_bd.start_h), max_start)

    c1, c2, c3 = st.columns(3)
    with c1:
        machine_id = st.selectbox(
            "Machine that breaks down",
            options=machine_ids,
            index=default_idx,
            help="Select the machine that becomes unavailable during the breakdown.",
        )
    with c2:
        start_h = st.slider(
            "Breakdown starts at working hour",
            min_value=0.0,
            max_value=max_start,
            value=default_start,
            step=config.BREAKDOWN_STEP_H,
            help="Working hours elapsed since plan start when the breakdown begins.",
        )
    with c3:
        duration_h = st.slider(
            "Breakdown duration (hours)",
            min_value=config.BREAKDOWN_STEP_H,
            max_value=config.BREAKDOWN_MAX_DURATION_H,
            value=float(default_bd.duration_h),
            step=config.BREAKDOWN_STEP_H,
            help="Total working hours the machine remains unavailable for repair.",
        )

    bd = Breakdown(machine_id=machine_id, start_h=start_h, duration_h=duration_h)
    start_dt = working_calendar.to_datetime(bd.start_h, analysis.plan_start).strftime(
        config.DATETIME_FORMAT
    )
    end_dt = working_calendar.to_datetime(
        bd.end_h, analysis.plan_start, is_end=True
    ).strftime(config.DATETIME_FORMAT)
    st.caption(f"{bd.machine_id} is down from {start_dt} to {end_dt}.")
    return bd


def _render_breakdown_kpis(
    sim: pipeline.Simulation, analysis: pipeline.Analysis
) -> None:
    """Render four post-breakdown KPI cards with baseline deltas."""
    b = sim.impact.before
    a = sim.impact.after
    pct_diff = round(a.on_time_pct - b.on_time_pct, 1)
    late_diff = a.late_count - b.late_count
    tard_diff = round(a.total_tardiness_h - b.total_tardiness_h, 1)
    mk_diff = round(a.makespan_h - b.makespan_h, 1)
    finish_dt = working_calendar.to_datetime(
        a.makespan_h, analysis.plan_start, is_end=True
    )

    labels = config.BREAKDOWN_KPI_LABELS
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        labels[0],
        f"{a.met_deadline_count}/{a.job_count} ({a.on_time_pct:.1f}%)",
        delta=f"{pct_diff:+.1f} pts",
        delta_color=_delta_color(pct_diff, "normal"),
    )
    c2.metric(
        labels[1],
        a.late_count,
        delta=f"{late_diff:+d}",
        delta_color=_delta_color(float(late_diff), "inverse"),
    )
    c3.metric(
        labels[2],
        f"{a.total_tardiness_h:.1f} h",
        delta=f"{tard_diff:+.1f} h",
        delta_color=_delta_color(tard_diff, "inverse"),
    )
    c4.metric(
        labels[3],
        finish_dt.strftime(config.DATETIME_FORMAT),
        delta=f"{mk_diff:+.1f} h",
        delta_color=_delta_color(mk_diff, "inverse"),
    )


def _render_breakdown_charts(
    sim: pipeline.Simulation,
    problem: ProblemData,
    analysis: pipeline.Analysis,
) -> None:
    """Render before and after Gantt charts plus a table alternative for the after plan."""
    machine_ids = sorted(m.machine_id for m in problem.machines)
    before_records = engine.schedule_to_records(
        sim.baseline.schedule, analysis.plan_start
    )
    before_status = {r.job_id: r.status for r in sim.baseline.job_results}
    after_records = engine.schedule_to_records(
        sim.revised.schedule, analysis.plan_start
    )
    after_status = {r.job_id: r.status for r in sim.revised.job_results}
    bd = sim.breakdown

    st.subheader("Before the breakdown")
    st.caption("Original baseline schedule before the machine breakdown.")
    st.plotly_chart(
        charts.build_gantt(
            before_records, before_status, machine_ids, analysis.plan_start
        ),
        width="stretch",
        key="gantt_breakdown_before",
    )
    st.caption(_gantt_summary_caption(sim.baseline, len(machine_ids)))

    st.subheader("After re-planning")
    st.caption(
        "Work already finished or running on other machines stays fixed; the "
        "operation interrupted on the broken machine restarts from scratch."
    )
    st.plotly_chart(
        charts.build_gantt(
            after_records,
            after_status,
            machine_ids,
            analysis.plan_start,
            outage=(bd.machine_id, bd.start_h, bd.end_h),
        ),
        width="stretch",
        key="gantt_breakdown_after",
    )
    st.caption(_gantt_summary_caption(sim.revised, len(machine_ids), bd))
    with st.expander("View re-planned schedule as a table", expanded=False):
        st.dataframe(
            frames.schedule_frame(after_records), hide_index=True, width="stretch"
        )


def _render_breakdown_affected(sim: pipeline.Simulation) -> None:
    """Render the affected jobs comparison table."""
    st.subheader("Which jobs are affected")
    only_affected = st.checkbox(
        "Show only affected jobs",
        value=True,
        help="Hide jobs whose completion time did not change.",
    )
    df = frames.changes_frame(sim.impact, only_affected=only_affected)
    if df.empty:
        st.info("No job is affected by this breakdown.")
    else:
        st.dataframe(df, hide_index=True, width="stretch")


def _render_breakdown_alternatives(
    sim: pipeline.Simulation,
    result: advisor.RuleResult,
) -> None:
    """Render post-breakdown rule comparison and recovery recommendation."""
    st.subheader("Would a different rule recover better?")
    st.success(sim.recommendation.reason)
    rows = advisor.comparison_rows(sim.alternatives, sim.recommendation)
    st.dataframe(frames.comparison_frame(rows), hide_index=True, width="stretch")
    if sim.recommendation.best_rule == result.rule_name:
        st.caption(
            f"The currently selected rule (**{result.rule_name}**) remains the "
            f"recommended choice after this breakdown."
        )
    else:
        st.caption(
            f"**{sim.recommendation.best_rule}** would recover better than the "
            f"currently selected rule (**{result.rule_name}**)."
        )


def render_breakdown(
    result: advisor.RuleResult,
    problem: ProblemData,
    analysis: pipeline.Analysis,
) -> None:
    """Render the Breakdown what-if tab."""
    st.subheader("Breakdown what-if")
    st.write(
        "Pick a machine and a time to see how the plan changes and how to recover."
    )

    bd = _render_breakdown_controls(result, problem, analysis)
    try:
        sim = pipeline.simulate(problem, result, analysis.deadlines, bd)
    except ValueError:
        st.error(
            "This breakdown cannot be simulated. Please adjust the machine, "
            "start time or duration."
        )
        return

    st.warning(sim.explanation.summary)
    if sim.explanation.lines:
        st.markdown("\n".join(f"- {line}" for line in sim.explanation.lines))

    _render_breakdown_kpis(sim, analysis)
    _render_breakdown_charts(sim, problem, analysis)
    _render_breakdown_affected(sim)
    _render_breakdown_alternatives(sim, result)


def render_summary(
    result: advisor.RuleResult,
    problem: ProblemData,
    analysis: pipeline.Analysis,
) -> None:
    """Render the plain-language Summary tab."""
    st.subheader("Summary in plain language")
    st.caption(
        "This summary is generated from the numbers in the other tabs, using fixed "
        "rules. It shows what the data says, not predictions."
    )

    try:
        bd = pipeline.default_breakdown(problem, result)
        sim = pipeline.simulate(problem, result, analysis.deadlines, bd)
        impact = sim.impact
    except ValueError:
        impact = None

    summary = insights.build_summary(
        problem,
        result,
        analysis.results,
        analysis.recommendation,
        analysis.deadlines,
        impact,
    )

    action_title = config.SUMMARY_TITLES[4]
    for section in summary.sections:
        st.subheader(section.title)
        if section.title == action_title:
            st.markdown(
                "\n".join(
                    f"{idx}. {pt}" for idx, pt in enumerate(section.points, start=1)
                )
            )
        else:
            st.markdown("\n".join(f"- {pt}" for pt in section.points))

    with st.expander("What do these words mean?", expanded=False):
        st.dataframe(frames.glossary_frame(), hide_index=True, width="stretch")

    st.download_button(
        label="Download this summary (text)",
        data=frames.summary_text(summary),
        file_name=config.SUMMARY_FILE_NAME,
        mime="text/plain",
    )
