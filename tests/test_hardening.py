import io

import pandas as pd
import pytest

import config
from utils.io import read_csv_upload
from utils.validation import validate_all


def _valid_frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    jobs = pd.DataFrame(
        [
            {
                "job_id": "J01",
                "customer": "Acme",
                "product": "Widget",
                "priority": "1",
                "due_date": "2026-12-11",
            }
        ]
    )
    ops = pd.DataFrame(
        [
            {
                "job_id": "J01",
                "op_seq": "1",
                "machine_type": "Cutting",
                "duration_hours": "4.0",
            }
        ]
    )
    machines = pd.DataFrame(
        [{"machine_id": "CUT-1", "machine_type": "Cutting"}]
    )
    return jobs, ops, machines


@pytest.mark.parametrize("bad_dur", ["inf", "-inf", "nan", "1e308", 200.0001, 0, -1.0])
def test_duration_hardening_errors(bad_dur: object) -> None:
    jobs, ops, machines = _valid_frames()
    ops["duration_hours"] = ops["duration_hours"].astype(object)
    ops.loc[0, "duration_hours"] = bad_dur
    res = validate_all(jobs, ops, machines)
    assert not res.ok


def test_duration_boundary_max_passes() -> None:
    jobs, ops, machines = _valid_frames()
    ops.loc[0, "duration_hours"] = str(config.MAX_DURATION_HOURS)
    res = validate_all(jobs, ops, machines)
    assert res.ok


@pytest.mark.parametrize("bad_date", ["1999-12-31", "2019-12-31", "2101-01-01", "9999-12-31"])
def test_due_date_out_of_range_errors(bad_date: str) -> None:
    jobs, ops, machines = _valid_frames()
    jobs.loc[0, "due_date"] = bad_date
    res = validate_all(jobs, ops, machines)
    assert not res.ok
    assert any(config.PLAN_DATE_MIN in err and config.PLAN_DATE_MAX in err for err in res.errors)


@pytest.mark.parametrize("edge_date", ["2020-01-01", "2100-12-31"])
def test_due_date_range_boundaries_pass(edge_date: str) -> None:
    jobs, ops, machines = _valid_frames()
    jobs.loc[0, "due_date"] = edge_date
    res = validate_all(jobs, ops, machines)
    assert res.ok


def test_input_quirks_and_csv_encodings() -> None:
    jobs, ops, machines = _valid_frames()
    jobs.loc[0, "job_id"] = "  J01  "
    jobs.loc[0, "customer"] = "  =1+1  "
    ops.loc[0, "job_id"] = " J01 "
    res = validate_all(jobs, ops, machines)
    assert res.ok and res.cleaned is not None
    assert res.cleaned[0].loc[0, "job_id"] == "J01"
    assert res.cleaned[0].loc[0, "customer"] == "=1+1"

    plain_csv = (
        "job_id,customer,product,priority,due_date\n"
        'J01,"Acme, Inc.",Widget \u03b1,1,2026-12-11\n'
    ).encode("utf-8")
    bom_csv = b"\xef\xbb\xbf" + plain_csv
    crlf_csv = plain_csv.replace(b"\n", b"\r\n")
    spaced_header = (
        " job_id , customer , product , priority , due_date \n"
        'J01,"Acme, Inc.",Widget \u03b1,1,2026-12-11\n'
    ).encode("utf-8")

    df_plain, err1 = read_csv_upload(io.BytesIO(plain_csv), "jobs.csv")
    df_bom, err2 = read_csv_upload(io.BytesIO(bom_csv), "jobs.csv")
    df_crlf, err3 = read_csv_upload(io.BytesIO(crlf_csv), "jobs.csv")
    df_spaced, err4 = read_csv_upload(io.BytesIO(spaced_header), "jobs.csv")

    assert err1 is None and err2 is None and err3 is None and err4 is None
    assert df_plain is not None and df_bom is not None and df_crlf is not None and df_spaced is not None
    pd.testing.assert_frame_equal(df_plain, df_bom)
    pd.testing.assert_frame_equal(df_plain, df_crlf)
    pd.testing.assert_frame_equal(df_plain, df_spaced)

    header_only = io.BytesIO(b"job_id,customer,product,priority,due_date\n")
    df_h, err_h = read_csv_upload(header_only, "jobs.csv")
    assert err_h is None and df_h is not None
    res_h = validate_all(df_h, ops, machines)
    assert not res_h.ok and any("zero rows" in e for e in res_h.errors)


def test_validate_all_never_raises_on_degenerate_inputs() -> None:
    jobs, ops, machines = _valid_frames()
    assert not validate_all(None, ops, machines).ok
    assert not validate_all(jobs, None, machines).ok
    assert not validate_all(jobs, ops, None).ok

    bad_types = pd.DataFrame({"job_id": [1, 2], "customer": [object(), None]})
    nan_df = pd.DataFrame([[float("nan")] * 5], columns=config.REQUIRED_COLUMNS["jobs"])
    dup_cols = pd.DataFrame([[1, 2]], columns=["job_id", "job_id"])

    assert not validate_all(bad_types, ops, machines).ok
    assert not validate_all(nan_df, ops, machines).ok
    assert not validate_all(dup_cols, ops, machines).ok


def test_validation_result_ok_property() -> None:
    from utils.validation import ValidationResult

    ok_res = ValidationResult(errors=[], warnings=["warn"], cleaned=None)
    err_res = ValidationResult(errors=["bad"], warnings=[], cleaned=None)
    assert ok_res.ok is True
    assert err_res.ok is False
