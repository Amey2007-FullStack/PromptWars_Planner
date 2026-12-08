"""Pure pandas DataFrame builders for UI tables."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pandas as pd

import config
from scheduler.disruption import DisruptionImpact
from scheduler.insights import PlanSummary
from scheduler.metrics import JobResult, MachineLoad
from scheduler.models import ProblemData

_STATUS_RANK = {status: idx for idx, status in enumerate(config.STATUS_ORDER)}


def schedule_frame(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Build the schedule table DataFrame from engine.schedule_to_records output."""
    columns = ["Job", "Operation", "Machine", "Type", "Start", "End", "Hours"]
    rows = [
        {
            "Job": rec["job_id"],
            "Operation": rec["op_seq"],
            "Machine": rec["machine_id"],
            "Type": rec["machine_type"],
            "Start": rec["start"].strftime(config.DATETIME_FORMAT),
            "End": rec["end"].strftime(config.DATETIME_FORMAT),
            "Hours": round(float(rec["duration_h"]), 1),
        }
        for rec in records
    ]
    return pd.DataFrame(rows, columns=columns)


def jobs_frame(
    problem: ProblemData,
    job_results: Sequence[JobResult],
) -> pd.DataFrame:
    """Build the jobs status DataFrame ordered by status, slack, then job ID."""
    columns = [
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
    jobs_by_id = {job.job_id: job for job in problem.jobs}
    ordered = sorted(
        job_results,
        key=lambda r: (
            _STATUS_RANK.get(r.status, len(_STATUS_RANK)),
            r.slack_h,
            r.job_id,
        ),
    )
    rows = [
        {
            "Job": r.job_id,
            "Customer": r.customer,
            "Product": r.product,
            "Priority": config.PRIORITY_LABELS.get(r.priority, str(r.priority)),
            "Due date": jobs_by_id[r.job_id].due_date.isoformat(),
            "Finishes (hour)": round(r.finish_h, 1),
            "Due by (hour)": round(r.deadline_h, 1),
            "Slack (h)": round(r.slack_h, 1),
            "Late by (h)": round(r.tardiness_h, 1),
            "Status": r.status,
        }
        for r in ordered
    ]
    return pd.DataFrame(rows, columns=columns)


def machines_frame(machine_loads: Sequence[MachineLoad]) -> pd.DataFrame:
    """Build the machine load DataFrame sorted by machine ID."""
    columns = ["Machine", "Type", "Busy (h)", "Utilization (%)", "Operations"]
    ordered = sorted(machine_loads, key=lambda m: m.machine_id)
    rows = [
        {
            "Machine": m.machine_id,
            "Type": m.machine_type,
            "Busy (h)": round(m.busy_h, 1),
            "Utilization (%)": round(m.utilization * 100.0, 1),
            "Operations": m.operation_count,
        }
        for m in ordered
    ]
    return pd.DataFrame(rows, columns=columns)


def comparison_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Build the Rule Advisor comparison DataFrame from advisor.comparison_rows."""
    columns = [
        "Rule",
        "Jobs on time",
        "Jobs late",
        "On time (%)",
        "Total lateness (h)",
        "Plan finishes (hour)",
        "Avg utilization (%)",
        "Recommended",
    ]
    formatted = [
        {
            "Rule": r["rule"],
            "Jobs on time": r["jobs_on_time"],
            "Jobs late": r["jobs_late"],
            "On time (%)": r["on_time_pct"],
            "Total lateness (h)": round(float(r["total_tardiness_h"]), 1),
            "Plan finishes (hour)": round(float(r["makespan_h"]), 1),
            "Avg utilization (%)": r["avg_utilization_pct"],
            "Recommended": config.RECOMMENDED_CHOICE if r["recommended"] else "",
        }
        for r in rows
    ]
    return pd.DataFrame(formatted, columns=columns)


def problem_frames(
    problem: ProblemData,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Convert ProblemData back to DataFrames with original input column names."""
    jobs_df = pd.DataFrame(
        [
            {
                "job_id": j.job_id,
                "customer": j.customer,
                "product": j.product,
                "priority": j.priority,
                "due_date": j.due_date.isoformat(),
            }
            for j in problem.jobs
        ],
        columns=config.REQUIRED_COLUMNS["jobs"],
    )
    ops_df = pd.DataFrame(
        [
            {
                "job_id": op.job_id,
                "op_seq": op.op_seq,
                "machine_type": op.machine_type,
                "duration_hours": op.duration_hours,
            }
            for op in problem.operations
        ],
        columns=config.REQUIRED_COLUMNS["operations"],
    )
    machines_df = pd.DataFrame(
        [
            {
                "machine_id": m.machine_id,
                "machine_type": m.machine_type,
            }
            for m in problem.machines
        ],
        columns=config.REQUIRED_COLUMNS["machines"],
    )
    return jobs_df, ops_df, machines_df


def changes_frame(
    impact: DisruptionImpact,
    only_affected: bool = False,
) -> pd.DataFrame:
    """Build the job finish/status comparison DataFrame for a breakdown impact."""
    columns = [
        "Job",
        "Baseline finish (h)",
        "Revised finish (h)",
        "Delay (h)",
        "Status before",
        "Status after",
    ]
    ordered = sorted(
        impact.job_changes,
        key=lambda jc: (-jc.delay_h, jc.job_id),
    )
    if only_affected:
        ordered = [jc for jc in ordered if jc.delay_h > config.EPSILON]
    rows = [
        {
            "Job": jc.job_id,
            "Baseline finish (h)": round(jc.baseline_finish_h, 1),
            "Revised finish (h)": round(jc.revised_finish_h, 1),
            "Delay (h)": round(jc.delay_h, 1),
            "Status before": jc.baseline_status,
            "Status after": jc.revised_status,
        }
        for jc in ordered
    ]
    return pd.DataFrame(rows, columns=columns)


def summary_text(summary: PlanSummary) -> str:
    """Format a PlanSummary as plain text with '- ' bullets for download."""
    blocks: list[str] = []
    for section in summary.sections:
        lines = [section.title]
        lines.extend(f"- {point}" for point in section.points)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def glossary_frame() -> pd.DataFrame:
    """Build the plain-language glossary DataFrame from config.GLOSSARY."""
    return pd.DataFrame(
        [{"Term": term, "Meaning": meaning} for term, meaning in config.GLOSSARY],
        columns=["Term", "Meaning"],
    )
