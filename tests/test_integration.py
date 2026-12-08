import io
from datetime import date
from pathlib import Path

import config
from scheduler import explain
from scheduler.models import Breakdown, Job, Machine, Operation, ProblemData
from tests import helpers
from ui import pipeline
from utils import io as io_utils
from utils.validation import validate_all


def test_end_to_end_from_sample_files_and_bytesio() -> None:
    root = Path(__file__).resolve().parent.parent
    for use_bytes in (False, True):
        loaded = []
        for kind in ("jobs", "operations", "machines"):
            p = root / config.SAMPLE_FILES[kind]
            src = io.BytesIO(p.read_bytes()) if use_bytes else p
            df, err = io_utils.read_csv_upload(src, f"{kind}.csv")
            assert err is None and df is not None
            loaded.append(df)

        res = validate_all(*loaded)
        assert res.ok and res.errors == [] and res.cleaned is not None
        problem = io_utils.build_problem_data(*res.cleaned)
        assert (len(problem.jobs), len(problem.operations), len(problem.machines)) == (12, 44, 7)

        analysis = pipeline.run_analysis(problem, date.fromisoformat(config.SAMPLE_PLAN_START))
        rec_res = pipeline.select_result(analysis, config.RECOMMENDED_CHOICE)
        assert rec_res.rule_name == analysis.recommendation.best_rule

        for rule in config.RULE_NAMES:
            r = pipeline.select_result(analysis, rule)
            helpers.assert_valid_schedule(problem, r.schedule)
            assert r.metrics.met_deadline_count + r.metrics.late_count == 12
            exps = explain.explain_jobs(problem, r.schedule, analysis.deadlines)
            assert len(exps) == r.metrics.late_count + r.metrics.at_risk_count

        bd = pipeline.default_breakdown(problem, rec_res)
        sim = pipeline.simulate(problem, rec_res, analysis.deadlines, bd)
        helpers.assert_valid_replan(problem, rec_res.schedule, sim.revised.schedule, bd)
        assert len(sim.explanation.summary) > 0


def test_row_order_independence() -> None:
    jobs, ops, machines = io_utils.load_sample_frames()
    plan_start = date.fromisoformat(config.SAMPLE_PLAN_START)

    base_res = validate_all(jobs, ops, machines)
    assert base_res.ok and base_res.cleaned is not None
    base_analysis = pipeline.run_analysis(io_utils.build_problem_data(*base_res.cleaned), plan_start)

    shuf_jobs = jobs.sample(frac=1.0, random_state=42).reset_index(drop=True)
    shuf_ops = ops.sample(frac=1.0, random_state=42).reset_index(drop=True)
    shuf_machines = machines.sample(frac=1.0, random_state=42).reset_index(drop=True)

    shuf_res = validate_all(shuf_jobs, shuf_ops, shuf_machines)
    assert shuf_res.ok and shuf_res.cleaned is not None
    shuf_analysis = pipeline.run_analysis(io_utils.build_problem_data(*shuf_res.cleaned), plan_start)

    for b, s in zip(base_analysis.results, shuf_analysis.results):
        assert b.schedule.operations == s.schedule.operations


def test_plan_start_variants_including_sunday() -> None:
    res = validate_all(*io_utils.load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = io_utils.build_problem_data(*res.cleaned)

    # Mon 2026-12-07 through Sun 2026-12-13, plus Mon 2026-12-14
    analyses = {}
    for day in range(7, 15):
        d = date(2026, 12, day)
        a = pipeline.run_analysis(problem, d)
        for r in a.results:
            helpers.assert_valid_schedule(problem, r.schedule)
        analyses[d] = a

    sun = analyses[date(2026, 12, 13)]
    mon = analyses[date(2026, 12, 14)]
    assert sun.plan_start == mon.plan_start
    for sr, mr in zip(sun.results, mon.results):
        assert sr.schedule.operations == mr.schedule.operations


def test_single_job_single_operation_end_to_end() -> None:
    problem = ProblemData(
        jobs=(Job("J01", "Acme", "Part", 1, date(2026, 12, 10)),),
        operations=(Operation("J01", 1, "Cutting", 3.0),),
        machines=(Machine("CUT-1", "Cutting"),),
    )
    analysis = pipeline.run_analysis(problem, date(2026, 12, 9))
    for r in analysis.results:
        helpers.assert_valid_schedule(problem, r.schedule)
        explain.explain_jobs(problem, r.schedule, analysis.deadlines)

    rec = pipeline.select_result(analysis, config.RECOMMENDED_CHOICE)
    sim = pipeline.simulate(problem, rec, analysis.deadlines, Breakdown("CUT-1", 1.0, 2.0))
    helpers.assert_valid_replan(problem, rec.schedule, sim.revised.schedule, sim.breakdown)
