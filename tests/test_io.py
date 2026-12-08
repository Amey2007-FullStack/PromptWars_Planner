import io

import pytest

import config
from utils.io import (
    build_problem_data,
    load_sample_frames,
    read_csv_upload,
    template_csv,
)
from utils.validation import validate_all


def test_read_csv_upload_valid() -> None:
    buf = io.BytesIO(b" machine_id , machine_type \nCUT-1,Cutting\n")
    df, err = read_csv_upload(buf, "machines.csv")
    assert err is None
    assert df is not None
    assert list(df.columns) == ["machine_id", "machine_type"]
    assert len(df) == 1


def test_read_csv_upload_empty() -> None:
    buf = io.BytesIO(b"")
    df, err = read_csv_upload(buf, "empty.csv")
    assert df is None
    assert err is not None and "empty" in err.lower()


def test_read_csv_upload_binary_garbage() -> None:
    buf = io.BytesIO(b"\x00\x01\x02\xff\xfe\xfd\x00binary")
    df, err = read_csv_upload(buf, "bad.csv")
    assert df is None
    assert err is not None


def test_read_csv_upload_oversized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 10)
    buf = io.BytesIO(b"machine_id,machine_type\nCUT-1,Cutting\n")
    df, err = read_csv_upload(buf, "big.csv")
    assert df is None
    assert err is not None and "exceeds" in err.lower()


def test_load_sample_frames_counts() -> None:
    jobs, ops, machines = load_sample_frames()
    assert len(jobs) == 12
    assert len(ops) == 44
    assert len(machines) == 7


def test_build_problem_data_from_sample() -> None:
    jobs, ops, machines = load_sample_frames()
    result = validate_all(jobs, ops, machines)
    assert result.ok and result.cleaned is not None

    problem = build_problem_data(*result.cleaned)
    assert len(problem.jobs) == 12
    assert len(problem.operations) == 44
    assert len(problem.machines) == 7

    j02_ops = problem.operations_for("J02")
    assert len(j02_ops) == 5
    assert [op.op_seq for op in j02_ops] == [1, 2, 3, 4, 5]

    welding = problem.machines_of_type("Welding")
    assert [m.machine_id for m in welding] == ["WELD-1", "WELD-2"]


def test_template_csv() -> None:
    csv_text = template_csv("jobs")
    header = csv_text.splitlines()[0].split(",")
    assert header == config.REQUIRED_COLUMNS["jobs"]

    with pytest.raises(ValueError):
        template_csv("unknown_kind")
