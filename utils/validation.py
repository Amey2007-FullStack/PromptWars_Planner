"""Input schema, data type, and consistency validation for schedule CSVs."""

from __future__ import annotations

import datetime
import math
import re
from dataclasses import dataclass

import pandas as pd

import config

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MAX_EXAMPLES = 5


@dataclass
class ValidationResult:
    """Outcome of validating jobs, operations, and machines DataFrames."""

    errors: list[str]
    warnings: list[str]
    cleaned: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame] | None

    @property
    def ok(self) -> bool:
        """Return True when validation produced no errors."""
        return len(self.errors) == 0


def _append_capped(target: list[str], messages: list[str], limit: int = _MAX_EXAMPLES) -> None:
    """Append up to `limit` messages, summarizing any remaining count."""
    if not messages:
        return
    if len(messages) <= limit:
        target.extend(messages)
    else:
        target.extend(messages[:limit])
        target.append(f"...and {len(messages) - limit} more.")


def _row_num(idx: object) -> int:
    """Convert a DataFrame index label to a 1-based CSV row number (header is row 1)."""
    try:
        return int(idx) + 2  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 2


def _strip_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of df with column names and string cells whitespace-stripped."""
    cleaned = df.copy()
    cleaned.columns = [str(c).strip() for c in cleaned.columns]
    for col in cleaned.columns:
        cleaned[col] = cleaned[col].map(
            lambda v: v.strip() if isinstance(v, str) else v
        )
    return cleaned


def _is_blank(val: object) -> bool:
    """Return True if value is None, NaN, or empty/whitespace-only string."""
    if val is None:
        return True
    if isinstance(val, float) and math.isnan(val):
        return True
    try:
        if pd.isna(val):
            return True
    except (TypeError, ValueError):
        pass
    if isinstance(val, str) and val.strip() == "":
        return True
    return False


def _parse_whole_number(val: object) -> int | None:
    """Parse a value as an integer without accepting booleans or non-integers."""
    if isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val) or not val.is_integer():
            return None
        return int(val)
    if isinstance(val, str):
        s = val.strip()
        if re.fullmatch(r"[+-]?\d+", s):
            return int(s)
        return None
    return None


def _parse_iso_date(val: object) -> datetime.date | None:
    """Parse a strict YYYY-MM-DD date value."""
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not _DATE_PATTERN.match(s):
        return None
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        return None


def _check_structure(
    df: object,
    kind: str,
    filename: str,
    errors: list[str],
    warnings: list[str],
) -> pd.DataFrame | None:
    """Validate non-null, non-empty, required columns, and extra columns."""
    if df is None or not isinstance(df, pd.DataFrame):
        errors.append(f"{filename}: data is missing.")
        return None
    if len(df) == 0:
        errors.append(f"{filename}: file has zero rows.")
        return None

    stripped = _strip_frame(df)
    expected = config.REQUIRED_COLUMNS[kind]
    present = list(stripped.columns)
    missing = [col for col in expected if col not in present]
    if missing:
        errors.append(
            f"{filename}: missing required column(s): {', '.join(missing)}. "
            f"Expected: {', '.join(expected)}."
        )
        return None

    extra = [col for col in present if col not in expected]
    if extra:
        warnings.append(
            f"{filename}: extra column(s) ignored: {', '.join(extra)}."
        )
    return stripped


def validate_all(
    jobs_df: object,
    operations_df: object,
    machines_df: object,
) -> ValidationResult:
    """Validate jobs, operations, and machines DataFrames without raising."""
    errors: list[str] = []
    warnings: list[str] = []

    try:
        jobs = _check_structure(jobs_df, "jobs", "jobs.csv", errors, warnings)
        ops = _check_structure(
            operations_df, "operations", "operations.csv", errors, warnings
        )
        machines = _check_structure(
            machines_df, "machines", "machines.csv", errors, warnings
        )

        if jobs is None or ops is None or machines is None:
            return ValidationResult(errors=errors, warnings=warnings, cleaned=None)

        # Size limits
        if len(jobs) > config.MAX_JOBS:
            errors.append(
                f"jobs.csv: {len(jobs)} rows exceeds limit of {config.MAX_JOBS} jobs."
            )
        if len(ops) > config.MAX_OPERATIONS:
            errors.append(
                f"operations.csv: {len(ops)} rows exceeds limit of "
                f"{config.MAX_OPERATIONS} operations."
            )
        if len(machines) > config.MAX_MACHINES:
            errors.append(
                f"machines.csv: {len(machines)} rows exceeds limit of "
                f"{config.MAX_MACHINES} machines."
            )

        # Blank value checks across required columns
        for filename, frame, kind in (
            ("jobs.csv", jobs, "jobs"),
            ("operations.csv", ops, "operations"),
            ("machines.csv", machines, "machines"),
        ):
            blank_msgs: list[str] = []
            for idx, row in frame.iterrows():
                for col in config.REQUIRED_COLUMNS[kind]:
                    if _is_blank(row[col]):
                        blank_msgs.append(
                            f"{filename}, row {_row_num(idx)}: '{col}' is blank."
                        )
            _append_capped(errors, blank_msgs)

        # Validate ID lengths and uniqueness
        _validate_ids(jobs, "job_id", "jobs.csv", errors)
        _validate_ids(machines, "machine_id", "machines.csv", errors)

        # Validate jobs.priority and jobs.due_date
        parsed_priorities: list[int] = []
        prio_msgs: list[str] = []
        for idx, val in jobs["priority"].items():
            if _is_blank(val):
                parsed_priorities.append(0)
                continue
            p = _parse_whole_number(val)
            if p is None or p not in config.VALID_PRIORITIES:
                prio_msgs.append(
                    f"jobs.csv, row {_row_num(idx)}: priority must be 1, 2 or 3 "
                    f"(found '{val}')."
                )
                parsed_priorities.append(0)
            else:
                parsed_priorities.append(p)
        _append_capped(errors, prio_msgs)

        parsed_dates: list[datetime.date | None] = []
        date_msgs: list[str] = []
        min_date = datetime.date.fromisoformat(config.PLAN_DATE_MIN)
        max_date = datetime.date.fromisoformat(config.PLAN_DATE_MAX)
        for idx, val in jobs["due_date"].items():
            if _is_blank(val):
                parsed_dates.append(None)
                continue
            d = _parse_iso_date(val)
            if d is None:
                date_msgs.append(
                    f"jobs.csv, row {_row_num(idx)}: due_date must be YYYY-MM-DD "
                    f"(found '{val}')."
                )
                parsed_dates.append(None)
            elif d < min_date or d > max_date:
                date_msgs.append(
                    f"jobs.csv, row {_row_num(idx)}: due_date '{d.isoformat()}' "
                    f"must be between {config.PLAN_DATE_MIN} and {config.PLAN_DATE_MAX}."
                )
                parsed_dates.append(None)
            else:
                parsed_dates.append(d)
        _append_capped(errors, date_msgs)

        # Cross-reference jobs <-> operations
        job_ids_set = {
            str(v) for v in jobs["job_id"] if not _is_blank(v)
        }
        unknown_job_msgs: list[str] = []
        for idx, val in ops["job_id"].items():
            if not _is_blank(val) and str(val) not in job_ids_set:
                unknown_job_msgs.append(
                    f"operations.csv, row {_row_num(idx)}: unknown job_id '{val}'."
                )
        _append_capped(errors, unknown_job_msgs)

        op_job_ids_set = {
            str(v) for v in ops["job_id"] if not _is_blank(v)
        }
        missing_ops_msgs = [
            f"jobs.csv: job '{jid}' has no operations in operations.csv."
            for jid in sorted(job_ids_set - op_job_ids_set)
        ]
        _append_capped(errors, missing_ops_msgs)

        # Validate operations.op_seq
        parsed_seqs: list[int] = []
        seq_msgs: list[str] = []
        for idx, val in ops["op_seq"].items():
            if _is_blank(val):
                parsed_seqs.append(0)
                continue
            seq = _parse_whole_number(val)
            if seq is None or seq < 1:
                seq_msgs.append(
                    f"operations.csv, row {_row_num(idx)}: op_seq must be a whole "
                    f"number >= 1 (found '{val}')."
                )
                parsed_seqs.append(0)
            else:
                parsed_seqs.append(seq)
        _append_capped(errors, seq_msgs)

        # Check duplicate (job_id, op_seq) and contiguous 1..n per job
        seen_pairs: dict[tuple[str, int], int] = {}
        dup_seq_msgs: list[str] = []
        job_seqs: dict[str, list[int]] = {}
        for pos, (idx, row) in enumerate(ops.iterrows()):
            jid = str(row["job_id"]) if not _is_blank(row["job_id"]) else ""
            seq = parsed_seqs[pos]
            if jid and seq >= 1:
                pair = (jid, seq)
                if pair in seen_pairs:
                    dup_seq_msgs.append(
                        f"operations.csv, row {_row_num(idx)}: duplicate "
                        f"(job_id='{jid}', op_seq={seq})."
                    )
                else:
                    seen_pairs[pair] = _row_num(idx)
                job_seqs.setdefault(jid, []).append(seq)
        _append_capped(errors, dup_seq_msgs)

        gap_msgs: list[str] = []
        for jid, seqs in sorted(job_seqs.items()):
            unique_sorted = sorted(set(seqs))
            expected_seqs = list(range(1, len(unique_sorted) + 1))
            if unique_sorted != expected_seqs:
                gap_msgs.append(
                    f"operations.csv: job '{jid}' op_seq must be 1..{len(unique_sorted)} "
                    f"with no gaps (found {unique_sorted})."
                )
        _append_capped(errors, gap_msgs)

        # Validate operations.machine_type against machines.csv
        known_types = sorted(
            {str(v) for v in machines["machine_type"] if not _is_blank(v)}
        )
        known_types_set = set(known_types)
        unknown_type_msgs: list[str] = []
        for idx, val in ops["machine_type"].items():
            if not _is_blank(val) and str(val) not in known_types_set:
                unknown_type_msgs.append(
                    f"operations.csv, row {_row_num(idx)}: unknown machine_type "
                    f"'{val}'. Known types: {', '.join(known_types)}."
                )
        _append_capped(errors, unknown_type_msgs)

        # Validate operations.duration_hours
        parsed_durations: list[float] = []
        dur_msgs: list[str] = []
        long_dur_msgs: list[str] = []
        for idx, val in ops["duration_hours"].items():
            if _is_blank(val):
                parsed_durations.append(0.0)
                continue
            if isinstance(val, bool):
                dur_msgs.append(
                    f"operations.csv, row {_row_num(idx)}: duration_hours must be "
                    f"a positive number (found '{val}')."
                )
                parsed_durations.append(0.0)
                continue
            try:
                dur = float(val)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                dur_msgs.append(
                    f"operations.csv, row {_row_num(idx)}: duration_hours must be "
                    f"a positive number (found '{val}')."
                )
                parsed_durations.append(0.0)
                continue

            if math.isnan(dur) or math.isinf(dur):
                dur_msgs.append(
                    f"operations.csv, row {_row_num(idx)}: duration_hours must be "
                    f"a finite number (found '{val}')."
                )
                parsed_durations.append(0.0)
            elif dur <= 0:
                dur_msgs.append(
                    f"operations.csv, row {_row_num(idx)}: duration_hours must be "
                    f"a positive number (found '{val}')."
                )
                parsed_durations.append(0.0)
            elif dur > config.MAX_DURATION_HOURS:
                dur_msgs.append(
                    f"operations.csv, row {_row_num(idx)}: duration_hours ({dur}) "
                    f"must be at most {config.MAX_DURATION_HOURS:g} hours."
                )
                parsed_durations.append(0.0)
            else:
                parsed_durations.append(dur)
                if dur > config.LONG_DURATION_WARN_HOURS:
                    long_dur_msgs.append(
                        f"operations.csv, row {_row_num(idx)}: duration_hours ({dur}) "
                        f"exceeds {config.LONG_DURATION_WARN_HOURS} hours."
                    )
        _append_capped(errors, dur_msgs)
        _append_capped(warnings, long_dur_msgs)

        # Warn on unused machine types
        used_types = {
            str(v) for v in ops["machine_type"] if not _is_blank(v)
        }
        for mtype in sorted(known_types_set - used_types):
            warnings.append(
                f"machines.csv: machine_type '{mtype}' is not used by any operation."
            )

        if errors:
            return ValidationResult(errors=errors, warnings=warnings, cleaned=None)

        clean_jobs = jobs[config.REQUIRED_COLUMNS["jobs"]].copy()
        for col in ("job_id", "customer", "product"):
            clean_jobs[col] = clean_jobs[col].astype(str)
        clean_jobs["priority"] = parsed_priorities
        clean_jobs["due_date"] = parsed_dates
        clean_jobs = clean_jobs.reset_index(drop=True)

        clean_ops = ops[config.REQUIRED_COLUMNS["operations"]].copy()
        for col in ("job_id", "machine_type"):
            clean_ops[col] = clean_ops[col].astype(str)
        clean_ops["op_seq"] = parsed_seqs
        clean_ops["duration_hours"] = parsed_durations
        clean_ops = clean_ops.reset_index(drop=True)

        clean_machines = machines[config.REQUIRED_COLUMNS["machines"]].copy()
        for col in ("machine_id", "machine_type"):
            clean_machines[col] = clean_machines[col].astype(str)
        clean_machines = clean_machines.reset_index(drop=True)

        return ValidationResult(
            errors=errors,
            warnings=warnings,
            cleaned=(clean_jobs, clean_ops, clean_machines),
        )
    except Exception as exc:
        errors.append(f"Unexpected validation error: {exc}")
        return ValidationResult(errors=errors, warnings=warnings, cleaned=None)


def _validate_ids(
    frame: pd.DataFrame,
    col: str,
    filename: str,
    errors: list[str],
) -> None:
    """Check ID length limits and uniqueness within a DataFrame."""
    len_msgs: list[str] = []
    dup_msgs: list[str] = []
    seen: set[str] = set()
    for idx, val in frame[col].items():
        if _is_blank(val):
            continue
        s = str(val)
        if len(s) > config.MAX_ID_LENGTH:
            len_msgs.append(
                f"{filename}, row {_row_num(idx)}: {col} '{s}' exceeds "
                f"{config.MAX_ID_LENGTH} characters."
            )
        if s in seen:
            dup_msgs.append(
                f"{filename}, row {_row_num(idx)}: duplicate {col} '{s}'."
            )
        else:
            seen.add(s)
    _append_capped(errors, len_msgs)
    _append_capped(errors, dup_msgs)
