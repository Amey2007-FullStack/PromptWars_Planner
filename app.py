"""Streamlit application entry point for ShopFloor Planner."""

from datetime import date

import streamlit as st

import config
from scheduler.models import ProblemData
from ui import pipeline, sidebar, views


@st.cache_data(show_spinner=False)
def cached_analysis(problem: ProblemData, plan_start: date) -> pipeline.Analysis:
    """Cache rule comparison and scheduling analysis for identical inputs."""
    return pipeline.run_analysis(problem, plan_start)


def main() -> None:
    """Run the ShopFloor Planner Streamlit application."""
    st.set_page_config(page_title=config.APP_TITLE, layout="wide")
    views.render_header()

    state = sidebar.render_sidebar()
    if state is None:
        st.stop()
    assert state is not None

    views.render_warnings(state.warnings)

    try:
        analysis = cached_analysis(state.problem, state.plan_start)
        result = views.render_rule_choice(analysis)

        (
            tab_sched,
            tab_advisor,
            tab_jobs,
            tab_breakdown,
            tab_data,
            tab_summary,
        ) = st.tabs(list(config.TAB_NAMES))
        with tab_sched:
            views.render_kpis(result, analysis.plan_start)
            views.render_gantt(result, state.problem, analysis.plan_start, analysis)
            views.render_machine_load(result, state.problem)
        with tab_advisor:
            views.render_advisor(analysis)
        with tab_jobs:
            views.render_jobs(result, state.problem)
            views.render_explanations(result, state.problem, analysis)
        with tab_breakdown:
            views.render_breakdown(result, state.problem, analysis)
        with tab_data:
            views.render_data(state.problem)
        with tab_summary:
            views.render_summary(result, state.problem, analysis)
    except Exception as exc:
        st.error(
            "Something went wrong while building the schedule. "
            "Please check your data and try again."
        )
        st.caption(f"Details: {type(exc).__name__}: {exc}")
        st.stop()


main()
