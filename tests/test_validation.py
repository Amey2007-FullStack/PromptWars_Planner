import pandas as pd
import pytest

import config
from utils.io import load_sample_frames
from utils.validation import validate_all


def _base_frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    jobs = pd.DataFrame(
        [
            {
                "job_id": "J01",
                "customer": "Acme",
                "product": "Bracket",
                "priority": 1,
                "due_date": "2026-12-11",
            }
        ]
    )
    ops = pd.DataFrame(
        [
            {
                "job_id": "J01",
                "op_seq": 1,
                "machine_type": "Cutting",
                "duration_hours": 2.0,
            },
            {
                "job_id": "J01",
                "op_seq": 2,
                "machine_type": "Welding",
                "duration_hours": 3.0,
            },
        ]
    )
    machines = pd.DataFrame(
        [
            {"machine_id": "CUT-1", "machine_type": "Cutting"},
            {"machine_id": "WELD-1", "machine_type": "Welding"},
        ]
    )
    return jobs, ops, machines


def test_sample_data_passes_validation() -> None:
    jobs, ops, machines = load_sample_frames()
    result = validate_all(jobs, ops, machines)
    assert result.ok
    assert result.errors == []
    assert result.cleaned is not None


def test_missing_column() -> None:
    jobs, ops, machines = _base_frames()
    jobs = jobs.drop(columns=["due_date"])
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert result.cleaned is None
    assert any("due_date" in err for err in result.errors)


def test_extra_column_warning() -> None:
    jobs, ops, machines = _base_frames()
    jobs["notes"] = "rush"
    result = validate_all(jobs, ops, machines)
    assert result.ok
    assert result.cleaned is not None
    assert "notes" not in result.cleaned[0].columns
    assert any("extra column" in w.lower() for w in result.warnings)


def test_blank_value() -> None:
    jobs, ops, machines = _base_frames()
    jobs.loc[0, "customer"] = "   "
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("customer" in err and "blank" in err for err in result.errors)


def test_duplicate_job_id() -> None:
    jobs, ops, machines = _base_frames()
    jobs = pd.concat([jobs, jobs], ignore_index=True)
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("duplicate job_id" in err for err in result.errors)


def test_duplicate_machine_id() -> None:
    jobs, ops, machines = _base_frames()
    machines = pd.concat([machines, machines.iloc[[0]]], ignore_index=True)
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("duplicate machine_id" in err for err in result.errors)


def test_overlong_id() -> None:
    jobs, ops, machines = _base_frames()
    long_id = "J" * (config.MAX_ID_LENGTH + 1)
    jobs.loc[0, "job_id"] = long_id
    ops["job_id"] = long_id
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("exceeds" in err for err in result.errors)


def test_bad_priority() -> None:
    jobs, ops, machines = _base_frames()
    jobs["priority"] = jobs["priority"].astype(object)
    jobs.loc[0, "priority"] = "high"
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("priority" in err for err in result.errors)


def test_bad_date() -> None:
    jobs, ops, machines = _base_frames()
    jobs.loc[0, "due_date"] = "11-12-2026"
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("due_date" in err for err in result.errors)


def test_operation_unknown_job() -> None:
    jobs, ops, machines = _base_frames()
    ops.loc[0, "job_id"] = "J99"
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("unknown job_id 'J99'" in err for err in result.errors)


def test_job_with_no_operations() -> None:
    jobs, ops, machines = _base_frames()
    jobs = pd.concat(
        [
            jobs,
            pd.DataFrame(
                [
                    {
                        "job_id": "J02",
                        "customer": "Beta",
                        "product": "Frame",
                        "priority": 2,
                        "due_date": "2026-12-12",
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("J02" in err and "no operations" in err for err in result.errors)


def test_duplicate_job_op_seq() -> None:
    jobs, ops, machines = _base_frames()
    ops.loc[1, "op_seq"] = 1
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("duplicate" in err and "op_seq" in err for err in result.errors)


def test_gap_in_op_seq() -> None:
    jobs, ops, machines = _base_frames()
    ops.loc[1, "op_seq"] = 3
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("no gaps" in err for err in result.errors)


def test_unknown_machine_type() -> None:
    jobs, ops, machines = _base_frames()
    ops.loc[0, "machine_type"] = "Laser"
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("unknown machine_type 'Laser'" in err for err in result.errors)


@pytest.mark.parametrize("bad_duration", [0, -2.5, "abc"])
def test_bad_duration(bad_duration: object) -> None:
    jobs, ops, machines = _base_frames()
    ops["duration_hours"] = ops["duration_hours"].astype(object)
    ops.loc[0, "duration_hours"] = bad_duration
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("duration_hours" in err for err in result.errors)


def test_long_duration_warning() -> None:
    jobs, ops, machines = _base_frames()
    ops.loc[0, "duration_hours"] = float(config.LONG_DURATION_WARN_HOURS + 5)
    result = validate_all(jobs, ops, machines)
    assert result.ok
    assert any("exceeds" in w for w in result.warnings)


def test_size_limit_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "MAX_JOBS", 1)
    jobs, ops, machines = _base_frames()
    jobs = pd.concat(
        [
            jobs,
            pd.DataFrame(
                [
                    {
                        "job_id": "J02",
                        "customer": "Beta",
                        "product": "Frame",
                        "priority": 2,
                        "due_date": "2026-12-12",
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    result = validate_all(jobs, ops, machines)
    assert not result.ok
    assert any("exceeds limit" in err for err in result.errors)


def test_empty_frame() -> None:
    jobs, ops, machines = _base_frames()
    empty_jobs = jobs.iloc[0:0]
    result = validate_all(empty_jobs, ops, machines)
    assert not result.ok
    assert any("zero rows" in err for err in result.errors)


def test_none_input() -> None:
    _, ops, machines = _base_frames()
    result = validate_all(None, ops, machines)
    assert not result.ok
    assert any("missing" in err for err in result.errors)


def test_garbage_in_never_raises() -> None:
    garbage = pd.DataFrame({"a": [object(), None, [1, 2]], "b": [123, float("nan"), {}]})
    result = validate_all("not a df", garbage, 42)
    assert not result.ok
    assert result.cleaned is None
