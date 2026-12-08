import io
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import config
from scheduler import advisor, disruption, explain, insights
from scheduler.models import Breakdown, Job, Machine, Operation, ProblemData
from ui import charts, frames, pipeline
from utils.io import build_problem_data, load_sample_frames, read_csv_upload
from utils.validation import validate_all

_ROOT = Path(__file__).resolve().parent.parent


def _base_csv_bytes() -> tuple[bytes, bytes, bytes]:
    j = b"job_id,customer,product,priority,due_date\nJ01,Acme,Widget,1,2026-12-11\n"
    o = b"job_id,op_seq,machine_type,duration_hours\nJ01,1,Cutting,2.0\n"
    m = b"machine_id,machine_type\nCUT-1,Cutting\n"
    return j, o, m


def _validate_bytes(jb: bytes, ob: bytes, mb: bytes):
    jdf, jerr = read_csv_upload(io.BytesIO(jb), "jobs.csv")
    odf, oerr = read_csv_upload(io.BytesIO(ob), "operations.csv")
    mdf, merr = read_csv_upload(io.BytesIO(mb), "machines.csv")
    if jerr or oerr or merr:
        return None, [e for e in (jerr, oerr, merr) if e]
    res = validate_all(jdf, odf, mdf)
    return res, res.errors


def test_qa_valid_sample_and_extra_job() -> None:
    jobs, ops, machines = load_sample_frames()
    res = validate_all(jobs, ops, machines)
    assert res.ok and res.cleaned is not None
    p = build_problem_data(*res.cleaned)
    assert (len(p.jobs), len(p.operations), len(p.machines)) == (12, 44, 7)

    extra_job = pd.DataFrame(
        [{"job_id": "J13", "customer": "Zeta", "product": "Pin", "priority": "1", "due_date": "2026-12-14"}]
    )
    extra_op = pd.DataFrame(
        [{"job_id": "J13", "op_seq": "1", "machine_type": "Cutting", "duration_hours": "2.0"}]
    )
    res2 = validate_all(
        pd.concat([jobs, extra_job], ignore_index=True),
        pd.concat([ops, extra_op], ignore_index=True),
        machines,
    )
    assert res2.ok and res2.cleaned is not None
    p2 = build_problem_data(*res2.cleaned)
    assert (len(p2.jobs), len(p2.operations), len(p2.machines)) == (13, 45, 7)


def test_qa_file_format_edge_cases() -> None:
    jb, ob, mb = _base_csv_bytes()

    # Wrong file in jobs slot
    _, errs = _validate_bytes(ob, ob, mb)
    assert errs and "missing required column" in errs[0].lower()

    # Empty file
    _, errs = _validate_bytes(b"", ob, mb)
    assert errs and "empty" in errs[0].lower()

    # Header-only file
    _, errs = _validate_bytes(b"job_id,customer,product,priority,due_date\n", ob, mb)
    assert errs and "zero rows" in errs[0].lower()

    # Binary file renamed .csv
    _, errs = _validate_bytes(b"\x00\x01\x02\xff\xfe", ob, mb)
    assert errs and "valid text csv" in errs[0].lower()

    # Oversized > 1 MB
    big = b"job_id,customer,product,priority,due_date\n" + (b"J01,Acme,Widget,1,2026-12-11\n" * 40000)
    _, errs = _validate_bytes(big, ob, mb)
    assert errs and "exceeds" in errs[0].lower()

    # PDF renamed .csv
    _, errs = _validate_bytes(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\n", ob, mb)
    assert errs

    # Semicolon-separated
    _, errs = _validate_bytes(jb.replace(b",", b";"), ob, mb)
    assert errs and "missing required column" in errs[0].lower()

    # Different column-name casing
    _, errs = _validate_bytes(jb.replace(b"job_id", b"Job_ID"), ob, mb)
    assert errs and "missing required column" in errs[0].lower()

    # UTF-8 BOM, CRLF, extra spaces in headers, extra columns
    bom_res, errs = _validate_bytes(b"\xef\xbb\xbf" + jb.replace(b"\n", b"\r\n"), ob.replace(b"op_seq", b" op_seq "), mb)
    assert errs == [] and bom_res is not None and bom_res.ok

    jdf, _ = read_csv_upload(io.BytesIO(jb), "jobs.csv")
    odf, _ = read_csv_upload(io.BytesIO(ob), "operations.csv")
    mdf, _ = read_csv_upload(io.BytesIO(mb), "machines.csv")
    assert jdf is not None and odf is not None and mdf is not None
    jdf["extra_col"] = "ignored"
    extra_res = validate_all(jdf, odf, mdf)
    assert extra_res.ok and any("extra column" in w.lower() for w in extra_res.warnings)


def test_qa_bad_content_cases() -> None:
    jb, ob, mb = _base_csv_bytes()
    j0 = pd.read_csv(io.BytesIO(jb), dtype=str)
    o0 = pd.read_csv(io.BytesIO(ob), dtype=str)
    m0 = pd.read_csv(io.BytesIO(mb), dtype=str)

    # Duplicate job_id
    r = validate_all(pd.concat([j0, j0], ignore_index=True), o0, m0)
    assert not r.ok and any("duplicate job_id" in e for e in r.errors)

    # Duplicate machine_id
    r = validate_all(j0, o0, pd.concat([m0, m0], ignore_index=True))
    assert not r.ok and any("duplicate machine_id" in e for e in r.errors)

    # Unknown job_id in operations
    o_unk = o0.copy()
    o_unk.loc[0, "job_id"] = "J99"
    r = validate_all(j0, o_unk, m0)
    assert not r.ok and any("unknown job_id" in e for e in r.errors)

    # Job with no operations
    j_no_op = pd.concat([j0, pd.DataFrame([{"job_id": "J02", "customer": "B", "product": "P", "priority": "2", "due_date": "2026-12-12"}])], ignore_index=True)
    r = validate_all(j_no_op, o0, m0)
    assert not r.ok and any("no operations" in e for e in r.errors)

    # op_seq gap and duplicate
    o_gap = pd.concat([o0, pd.DataFrame([{"job_id": "J01", "op_seq": "3", "machine_type": "Cutting", "duration_hours": "1.0"}])], ignore_index=True)
    assert not validate_all(j0, o_gap, m0).ok
    o_dup = pd.concat([o0, o0], ignore_index=True)
    assert not validate_all(j0, o_dup, m0).ok

    # Unknown machine_type
    o_mt = o0.copy()
    o_mt.loc[0, "machine_type"] = "Laser"
    assert not validate_all(j0, o_mt, m0).ok

    # Bad priorities, dates, durations, IDs, size limits
    for bad_p in ("0", "4", "high"):
        jp = j0.copy()
        jp.loc[0, "priority"] = bad_p
        assert not validate_all(jp, o0, m0).ok

    for bad_d in ("2026-13-40", "12/12/2026", "", "1999-12-31", "2101-01-01"):
        jd = j0.copy()
        jd.loc[0, "due_date"] = bad_d
        assert not validate_all(jd, o0, m0).ok

    for bad_dur in ("0", "-2", "abc", "inf", "nan", "200.5"):
        od = o0.copy()
        od.loc[0, "duration_hours"] = bad_dur
        assert not validate_all(j0, od, m0).ok

    jid_long = j0.copy()
    jid_long.loc[0, "job_id"] = "J" * 31
    o_long = o0.copy()
    o_long.loc[0, "job_id"] = "J" * 31
    assert not validate_all(jid_long, o_long, m0).ok

    # Exceeding limits: 201 jobs, 1001 ops, 51 machines
    j201 = pd.concat([j0.assign(job_id=f"J{i:03d}") for i in range(201)], ignore_index=True)
    o201 = pd.concat([o0.assign(job_id=f"J{i:03d}") for i in range(201)], ignore_index=True)
    assert not validate_all(j201, o201, m0).ok

    o1001 = pd.concat([o0.assign(op_seq=str(i + 1)) for i in range(1001)], ignore_index=True)
    assert not validate_all(j0, o1001, m0).ok

    m51 = pd.concat([m0.assign(machine_id=f"M{i:02d}") for i in range(51)], ignore_index=True)
    assert not validate_all(j0, o0, m51).ok

    # Mixed >5 errors cap
    j_many = pd.concat([j0.assign(job_id=f"J{i:02d}", priority="bad") for i in range(8)], ignore_index=True)
    o_many = pd.concat([o0.assign(job_id=f"J{i:02d}") for i in range(8)], ignore_index=True)
    res_many = validate_all(j_many, o_many, m0)
    assert not res_many.ok
    assert any("...and 3 more." in e for e in res_many.errors)

    # Unicode, quoted commas, formula text
    j_uni = j0.copy()
    j_uni.loc[0, "customer"] = "=1+1, Acme \u03b1"
    res_uni = validate_all(j_uni, o0, m0)
    assert res_uni.ok and res_uni.cleaned is not None
    assert res_uni.cleaned[0].loc[0, "customer"] == "=1+1, Acme \u03b1"


def test_qa_edge_valid_datasets_full_pipeline() -> None:
    # Single job, single op, Sunday plan start, 200h op
    p1 = ProblemData(
        jobs=(Job("J01", "Acme", "Widget", 1, date(2026, 12, 15)),),
        operations=(Operation("J01", 1, "Cutting", 200.0),),
        machines=(Machine("CUT-1", "Cutting"),),
    )
    a1 = pipeline.run_analysis(p1, date(2026, 12, 13))  # Sunday
    assert a1.plan_start == date(2026, 12, 14)
    for r in a1.results:
        bd = pipeline.default_breakdown(p1, r)
        sim = pipeline.simulate(p1, r, a1.deadlines, bd)
        explain.explain_jobs(p1, r.schedule, a1.deadlines)
        insights.build_summary(p1, r, a1.results, a1.recommendation, a1.deadlines, sim.impact)
        charts.build_gantt(
            list(__import__("scheduler.engine", fromlist=["schedule_to_records"]).schedule_to_records(sim.revised.schedule, a1.plan_start)),
            {jr.job_id: jr.status for jr in sim.revised.job_results},
            ["CUT-1"],
            a1.plan_start,
            outage=(bd.machine_id, bd.start_h, bd.end_h),
        )
