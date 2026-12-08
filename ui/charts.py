"""Pure Plotly chart builders for ShopFloor Planner."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import plotly.graph_objects as go

import config
from scheduler import working_calendar


def _marker_style(status: str) -> dict[str, Any]:
    """Build accessible fill colour and optional low-contrast pattern for a status."""
    marker: dict[str, Any] = {"color": config.STATUS_COLORS[status]}
    pattern_shape = config.STATUS_PATTERNS.get(status, "")
    if pattern_shape:
        fg = (
            "rgba(255, 255, 255, 0.25)"
            if status == config.STATUS_LATE
            else "rgba(0, 0, 0, 0.16)"
        )
        marker["pattern"] = {
            "shape": pattern_shape,
            "fgcolor": fg,
            "solidity": 0.25,
        }
    return marker


def _status_trace(status: str, group: list[dict[str, Any]]) -> go.Bar:
    """Create a horizontal bar trace for all operations with a given status."""
    customdata = [
        [
            rec["job_id"],
            rec["op_seq"],
            rec["machine_id"],
            rec["start"].strftime(config.DATETIME_FORMAT),
            rec["end"].strftime(config.DATETIME_FORMAT),
            round(float(rec["duration_h"]), 1),
            status,
        ]
        for rec in group
    ]
    return go.Bar(
        orientation="h",
        name=status,
        x=[rec["duration_h"] for rec in group],
        base=[rec["start_h"] for rec in group],
        y=[rec["machine_id"] for rec in group],
        text=[rec["job_id"] for rec in group],
        textposition="inside",
        insidetextanchor="middle",
        textfont={"color": config.STATUS_TEXT_COLORS[status]},
        marker=_marker_style(status),
        customdata=customdata,
        hovertemplate=(
            "<b>Job %{customdata[0]}</b> (Op %{customdata[1]})<br>"
            "Machine: %{customdata[2]}<br>"
            "Start: %{customdata[3]}<br>"
            "End: %{customdata[4]}<br>"
            "Duration: %{customdata[5]} h<br>"
            "Status: %{customdata[6]}<extra></extra>"
        ),
    )


def _outage_trace(outage: tuple[str, float, float], plan_start: date) -> go.Bar:
    """Create the horizontal bar trace for a machine downtime window."""
    out_machine, out_start, out_end = outage
    start_dt = working_calendar.to_datetime(out_start, plan_start).strftime(
        config.DATETIME_FORMAT
    )
    end_dt = working_calendar.to_datetime(
        out_end, plan_start, is_end=True
    ).strftime(config.DATETIME_FORMAT)
    return go.Bar(
        orientation="h",
        name=config.DOWNTIME_LABEL,
        x=[out_end - out_start],
        base=[out_start],
        y=[out_machine],
        text=["DOWN"],
        textposition="inside",
        insidetextanchor="middle",
        textfont={"color": config.DOWNTIME_TEXT_COLOR},
        marker={
            "color": config.DOWNTIME_COLOR,
            "pattern": {
                "shape": config.DOWNTIME_PATTERN,
                "fgcolor": "rgba(255, 255, 255, 0.25)",
                "solidity": 0.25,
            },
        },
        customdata=[[out_machine, start_dt, end_dt, round(out_end - out_start, 1)]],
        hovertemplate=(
            "<b>Machine down</b><br>"
            "Machine: %{customdata[0]}<br>"
            "Start: %{customdata[1]}<br>"
            "End: %{customdata[2]}<br>"
            "Duration: %{customdata[3]} h<extra></extra>"
        ),
    )


def _configure_gantt_layout(
    fig: go.Figure,
    machine_ids: Sequence[str],
    max_h: float,
    plan_start: date,
) -> None:
    """Configure axes, working-day grid ticks, legend, and height."""
    hpd = config.HOURS_PER_DAY
    num_days = max(1, math.ceil(max_h / hpd))
    tick_vals = [day * hpd for day in range(num_days + 1)]
    tick_text = [
        working_calendar.to_datetime(val, plan_start).strftime(config.DATE_FORMAT_SHORT)
        for val in tick_vals
    ]
    height = max(
        config.GANTT_MIN_HEIGHT_PX,
        90 + config.GANTT_ROW_HEIGHT_PX * len(machine_ids),
    )
    fig.update_layout(
        barmode="overlay",
        height=height,
        margin={"l": 10, "r": 10, "t": 40, "b": 40},
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "left",
            "x": 0.0,
        },
        xaxis={
            "title": f"Working hours from plan start ({hpd} h per day)",
            "tickmode": "array",
            "tickvals": tick_vals,
            "ticktext": tick_text,
            "range": [0, num_days * hpd],
            "showgrid": True,
            "gridcolor": "rgba(100, 116, 139, 0.25)",
            "griddash": "dot",
        },
        yaxis={
            "categoryorder": "array",
            "categoryarray": list(machine_ids),
            "autorange": "reversed",
            "title": "Machine",
        },
    )


def build_gantt(
    records: list[dict[str, Any]],
    job_status: Mapping[str, str],
    machine_ids: Sequence[str],
    plan_start: date,
    outage: tuple[str, float, float] | None = None,
) -> go.Figure:
    """Build an accessible horizontal Gantt chart grouped by job status."""
    if not records:
        raise ValueError("Cannot build Gantt chart from empty records.")
    if outage is not None:
        out_machine, out_start, out_end = outage
        if out_machine not in machine_ids:
            raise ValueError(f"Unknown machine_id '{out_machine}' in outage.")
        if out_end <= out_start:
            raise ValueError("Outage end_h must be greater than start_h.")

    fig = go.Figure()
    for status in config.STATUS_ORDER:
        group = [
            rec
            for rec in records
            if job_status.get(rec["job_id"], config.STATUS_ON_TIME) == status
        ]
        if group:
            fig.add_trace(_status_trace(status, group))

    max_h = max(float(rec["end_h"]) for rec in records)
    if outage is not None:
        max_h = max(max_h, float(outage[2]))
        fig.add_trace(_outage_trace(outage, plan_start))

    _configure_gantt_layout(fig, machine_ids, max_h, plan_start)
    return fig
