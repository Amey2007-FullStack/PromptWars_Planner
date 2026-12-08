"""CSV loading, sample data access, and ProblemData conversion helpers."""

from __future__ import annotations

import io
from pathlib import Path
from typing import IO, Union

import pandas as pd

import config
from scheduler.models import Job, Machine, Operation, ProblemData

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

_TEMPLATE_EXAMPLES = {
    "jobs": ["J01", "Alpha Auto Parts", "Bracket set", "1", "2026-12-11"],
    "operations": ["J01", "1", "Cutting", "2.0"],
    "machines": ["CUT-1", "Cutting"],
}


def _read_raw_bytes(
    file_like_or_path: Union[str, Path, IO[bytes], IO[str]],
    label: str,
) -> tuple[bytes | None, str | None]:
    """Read raw bytes from a path or file-like object while enforcing size limits."""
    try:
        if isinstance(file_like_or_path, (str, Path)):
            path = Path(file_like_or_path)
            if not path.is_file():
                return None, f"{label}: file not found."
            if path.stat().st_size > config.MAX_UPLOAD_BYTES:
                return None, (
                    f"{label}: file exceeds the maximum size of "
                    f"{config.MAX_UPLOAD_BYTES:,} bytes."
                )
            return path.read_bytes(), None

        if hasattr(file_like_or_path, "seek"):
            file_like_or_path.seek(0)
        data = file_like_or_path.read(config.MAX_UPLOAD_BYTES + 1)
        if hasattr(file_like_or_path, "seek"):
            file_like_or_path.seek(0)

        if isinstance(data, str):
            raw = data.encode("utf-8")
        elif isinstance(data, (bytes, bytearray)):
            raw = bytes(data)
        else:
            return None, f"{label}: unsupported file input."

        if len(raw) > config.MAX_UPLOAD_BYTES:
            return None, (
                f"{label}: file exceeds the maximum size of "
                f"{config.MAX_UPLOAD_BYTES:,} bytes."
            )
        return raw, None
    except Exception as exc:
        return None, f"{label}: could not read file ({exc})."


def _looks_binary(raw: bytes) -> bool:
    """Return True if raw bytes contain NUL or unexpected control characters."""
    if b"\x00" in raw:
        return True
    sample = raw[:4096]
    control_count = sum(1 for b in sample if b < 32 and b not in (9, 10, 13))
    return control_count > 0


def read_csv_upload(
    file_like_or_path: Union[str, Path, IO[bytes], IO[str]],
    label: str,
) -> tuple[pd.DataFrame | None, str | None]:
    """Safely parse a CSV upload or file path into a DataFrame.

    Returns (DataFrame, None) on success or (None, friendly_error) on failure.
    """
    raw, err = _read_raw_bytes(file_like_or_path, label)
    if err is not None or raw is None:
        return None, err

    if len(raw.strip()) == 0:
        return None, f"{label}: file is empty."

    if _looks_binary(raw):
        return None, f"{label}: file does not appear to be a valid text CSV."

    last_error: str | None = None
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            text = raw.decode(encoding)
            df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=True)
            df.columns = [str(col).strip() for col in df.columns]
            if len(df.columns) == 0:
                return None, f"{label}: file has no columns."
            return df, None
        except pd.errors.EmptyDataError:
            return None, f"{label}: file is empty."
        except (UnicodeDecodeError, pd.errors.ParserError, ValueError) as exc:
            last_error = str(exc)

    return None, f"{label}: could not parse CSV ({last_error})."


def load_sample_frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load the built-in sample CSV files relative to the project root."""
    frames: list[pd.DataFrame] = []
    for key in ("jobs", "operations", "machines"):
        path = _PROJECT_ROOT / config.SAMPLE_FILES[key]
        df, err = read_csv_upload(path, f"sample_{key}.csv")
        if err is not None or df is None:
            raise FileNotFoundError(err or f"Missing sample file: {path}")
        frames.append(df)
    return frames[0], frames[1], frames[2]


def build_problem_data(
    jobs_df: pd.DataFrame,
    operations_df: pd.DataFrame,
    machines_df: pd.DataFrame,
) -> ProblemData:
    """Convert validated and cleaned DataFrames into a ProblemData instance."""
    jobs = tuple(
        Job(
            job_id=str(row.job_id),
            customer=str(row.customer),
            product=str(row.product),
            priority=int(row.priority),
            due_date=(
                row.due_date.date()
                if hasattr(row.due_date, "date")
                else row.due_date
            ),
        )
        for row in jobs_df.itertuples(index=False)
    )
    operations = tuple(
        Operation(
            job_id=str(row.job_id),
            op_seq=int(row.op_seq),
            machine_type=str(row.machine_type),
            duration_hours=float(row.duration_hours),
        )
        for row in operations_df.itertuples(index=False)
    )
    machines = tuple(
        Machine(
            machine_id=str(row.machine_id),
            machine_type=str(row.machine_type),
        )
        for row in machines_df.itertuples(index=False)
    )
    return ProblemData(jobs=jobs, operations=operations, machines=machines)


def template_csv(kind: str) -> str:
    """Return a CSV template string with header and one example row."""
    if kind not in config.REQUIRED_COLUMNS:
        raise ValueError(
            f"Unknown template kind '{kind}'. Expected one of: "
            f"{', '.join(config.REQUIRED_COLUMNS)}."
        )
    header = ",".join(config.REQUIRED_COLUMNS[kind])
    example = ",".join(_TEMPLATE_EXAMPLES[kind])
    return f"{header}\n{example}\n"
