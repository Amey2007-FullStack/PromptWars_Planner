"""Streamlit sidebar widgets for data loading, plan start date, and validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
import streamlit as st

import config
from scheduler import working_calendar
from scheduler.models import ProblemData
from utils import io as io_utils
from utils import validation


@dataclass(frozen=True)
class SidebarState:
    """Validated inputs and metadata returned by the sidebar."""

    problem: ProblemData
    plan_start: date
    warnings: list[str]
    source: str


def _render_sample_source() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load built-in sample CSVs and display a summary caption."""
    jobs_df, ops_df, machines_df = io_utils.load_sample_frames()
    st.caption(
        f"Sample data: a fictional fabrication shop with {len(jobs_df)} jobs, "
        f"{len(ops_df)} operations, and {len(machines_df)} machines."
    )
    return jobs_df, ops_df, machines_df


def _render_upload_source() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame] | None:
    """Render CSV uploaders and template download buttons; return frames or None."""
    frames: dict[str, pd.DataFrame] = {}
    parse_failed = False

    for kind in ("jobs", "operations", "machines"):
        cols = ", ".join(config.REQUIRED_COLUMNS[kind])
        uploaded = st.file_uploader(
            f"{kind}.csv (required: {cols})",
            type=["csv"],
            key=f"upload_{kind}",
        )
        st.download_button(
            label=f"Download {kind}_template.csv",
            data=io_utils.template_csv(kind),
            file_name=f"{kind}_template.csv",
            mime="text/csv",
            key=f"template_{kind}",
        )
        if uploaded is not None:
            df, err = io_utils.read_csv_upload(uploaded, f"{kind}.csv")
            if err is not None or df is None:
                st.error(err or f"{kind}.csv: could not read file.")
                parse_failed = True
            else:
                frames[kind] = df

    if parse_failed:
        return None
    if len(frames) < 3:
        st.info("Upload all three files to continue.")
        return None
    return frames["jobs"], frames["operations"], frames["machines"]


def _render_plan_start(source: str) -> date:
    """Render the plan start date picker and non-working-day notice."""
    st.subheader("2. Plan start date")
    default_date = (
        date.fromisoformat(config.SAMPLE_PLAN_START)
        if source == config.SOURCE_SAMPLE
        else working_calendar.next_working_day(date.today())
    )
    chosen = st.date_input(
        "Plan start date",
        value=default_date,
        min_value=date.fromisoformat(config.PLAN_DATE_MIN),
        max_value=date.fromisoformat(config.PLAN_DATE_MAX),
        help="First working day for the schedule (non-working days roll forward).",
        key="plan_start_date",
    )
    if isinstance(chosen, (tuple, list)):
        chosen = chosen[0] if chosen else default_date
    if not isinstance(chosen, date):
        chosen = default_date
    if not working_calendar.is_working_day(chosen):
        rolled = working_calendar.next_working_day(chosen)
        st.caption(
            f"Selected date is not a working day. The plan will start on "
            f"{rolled.strftime(config.DATE_FORMAT_SHORT)} at "
            f"{config.SHIFT_START_HOUR:02d}:00."
        )
    return chosen


def _render_theme_toggle() -> None:
    """Render an in-app Light/Dark mode toggle in the sidebar."""
    dark_mode = st.toggle(
        "Dark mode",
        value=False,
        help="Switch the interface between light and dark colours.",
        key="dark_mode_toggle",
    )
    if dark_mode:
        bg = config.DARK_BG_COLOR
        sec_bg = config.DARK_SECONDARY_BG_COLOR
        fg = config.DARK_TEXT_COLOR
        st.html(
            f"""
            <style>
            :root, .stApp, [data-testid="stAppViewContainer"] {{
                --background-color: {bg};
                --secondary-background-color: {sec_bg};
                --text-color: {fg};
                color-scheme: dark;
                background-color: {bg};
                color: {fg};
            }}
            [data-testid="stSidebar"], [data-testid="stSidebar"] > div {{
                background-color: {sec_bg};
                color: {fg};
            }}
            [data-testid="stHeader"] {{
                background-color: {bg};
                color: {fg};
            }}
            </style>
            """
        )


def render_sidebar() -> SidebarState | None:
    """Render the sidebar controls and return SidebarState when valid data is ready."""
    with st.sidebar:
        _render_theme_toggle()
        st.subheader("1. Choose data")
        source = st.radio(
            "Data source",
            options=[config.SOURCE_SAMPLE, config.SOURCE_UPLOAD],
            index=0,
            key="data_source",
        )

        raw_frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame] | None
        if source == config.SOURCE_SAMPLE:
            raw_frames = _render_sample_source()
        else:
            raw_frames = _render_upload_source()

        plan_start = _render_plan_start(source)

        if raw_frames is None:
            return None

        result = validation.validate_all(*raw_frames)
        if not result.ok or result.cleaned is None:
            bullets = "\n".join(f"- {msg}" for msg in result.errors)
            st.error(f"**Please fix these data issues:**\n{bullets}")
            return None

        problem = io_utils.build_problem_data(*result.cleaned)
        return SidebarState(
            problem=problem,
            plan_start=plan_start,
            warnings=result.warnings,
            source=source,
        )
