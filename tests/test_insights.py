from datetime import date

import pytest

import config
from scheduler import advisor, disruption, insights
from scheduler.models import Breakdown, Job, Machine, Operation, ProblemData
from ui import frames, pipeline
from utils.io import build_problem_data, load_sample_frames
from utils.validation import validate_all


def _make_problem(
    jobs_spec: list[tuple[str, list[tuple[str, float]]]],
    machines_spec: list[tuple[str, str]],
) -> ProblemData:
    dummy_due = date(2026, 12, 15)
    jobs = tuple(Job(jid, "Acme", "Widget", 2, dummy_due) for jid, _ in jobs_spec)
    ops = tuple(
        Operation(jid, seq, mtype, dur)
        for jid, op_list in jobs_spec
        for seq, (mtype, dur) in enumerate(op_list, start=1)
    )
    machines = tuple(Machine(mid, mtype) for mid, mtype in machines_spec)
    return ProblemData(jobs=jobs, operations=ops, machines=machines)


def test_insights_case_b_edd_and_spt() -> None:
    problem = _make_problem(
        [("J1", [("Cutting", 3.0)]), ("J2", [("Cutting", 2.0)])],
        [("M1", "Cutting")],
    )
    deadlines = {"J1": 3.0, "J2": 4.0}
    results = advisor.compare_rules(problem, deadlines)
    rec = advisor.recommend(results)
    edd = next(r for r in results if r.rule_name == "EDD")

    summary = insights.build_summary(problem, edd, results, rec, deadlines)
    assert [s.title for s in summary.sections] == list(config.SUMMARY_TITLES)
    assert summary.sections[0].points == (
        "1 of 2 job(s) will be delivered late, and 1 more job(s) are close to their deadline.",
        "This plan uses EDD (earliest deadline first), the method the app recommends for this data.",
        "All work is finished after 5.0 working hours.",
    )
    assert summary.sections[1].points == (
        "J2 (Acme) is late by 1.0h.",
        "Close to the deadline (less than 4.0h to spare): J1.",
        "The busiest machine is M1 (Cutting), working 100% of the time.",
    )
    assert summary.sections[2].points == (
        "Cutting is the bottleneck: jobs spent 3.0h in total waiting for Cutting machines, which were busy 100% of the time.",
    )
    assert summary.sections[3].points == (
        "Cutting has only one machine and is busy 100% of the time, so any breakdown there will delay jobs directly.",
        "1 job(s) have almost no spare time, so a small delay (a late material delivery or a short stoppage) could make them late.",
    )
    assert summary.sections[4].points == (
        "Add capacity on Cutting: use overtime, another shift or an extra machine, or move work that does not need Cutting elsewhere.",
        "Keep a close eye on J1; these jobs have the least spare time.",
        "Prepare a backup plan for Cutting (it has only one machine): arrange a quick repair or an alternative machine.",
    )
    assert summary.sections[5].points == (
        "Best method: EDD (1/2 jobs on time, 1.0h total lateness). Weakest method: SPT (1/2 jobs on time, 2.0h total lateness).",
    )

    spt = next(r for r in results if r.rule_name == "SPT")
    spt_summary = insights.build_summary(problem, spt, results, rec, deadlines)
    assert spt_summary.sections[0].points[1] == (
        "This plan uses SPT (shortest operation first); the app recommends EDD (earliest deadline first) for this data."
    )
    assert spt_summary.sections[4].points[1] == (
        "Switch to EDD: it gives 1/2 on-time jobs versus 1/2 for the current plan."
    )


def test_insights_all_clear() -> None:
    problem = _make_problem(
        [("J1", [("Cutting", 2.0)])],
        [("CUT-1", "Cutting"), ("CUT-2", "Cutting")],
    )
    deadlines = {"J1": 10.0}
    results = advisor.compare_rules(problem, deadlines)
    rec = advisor.recommend(results)
    edd = next(r for r in results if r.rule_name == "EDD")

    summary = insights.build_summary(problem, edd, results, rec, deadlines)
    assert summary.sections[0].points == (
        "All 1 job(s) are on track to be delivered on time, with a comfortable margin.",
        "This plan uses EDD (earliest deadline first), the method the app recommends for this data.",
        "All work is finished after 2.0 working hours.",
    )
    assert summary.sections[1].points == (
        "No job is late or close to its deadline.",
        "The busiest machine is CUT-1 (Cutting), working 100% of the time.",
        "The least used machine is CUT-2 (Cutting), working 0% of the time.",
    )
    assert summary.sections[2].points == (
        "No machine type caused queueing: jobs did not have to wait for machines.",
    )
    assert summary.sections[3].points == ("No major risks were found in this data.",)
    assert summary.sections[4].points == (
        "No action is needed. Re-check the plan whenever jobs or machines change.",
    )
    assert summary.sections[5].points == (
        "All 4 methods give the same result on this data, so the choice of method does not matter here.",
    )


def test_insights_disruption_examples() -> None:
    problem = _make_problem(
        [
            ("J1", [("Cutting", 2.0), ("Welding", 3.0)]),
            ("J2", [("Cutting", 1.0), ("Welding", 2.0)]),
            ("J3", [("Cutting", 3.0), ("Welding", 1.0)]),
        ],
        [("CUT-1", "Cutting"), ("WELD-1", "Welding")],
    )
    deadlines = {"J1": 6.0, "J2": 5.0, "J3": 12.0}
    results = advisor.compare_rules(problem, deadlines)
    rec = advisor.recommend(results)
    edd = next(r for r in results if r.rule_name == "EDD")

    bd1 = Breakdown("WELD-1", 3.0, 2.0)
    rev1 = disruption.replan(problem, edd.schedule, bd1, deadlines)
    imp1 = disruption.assess_impact(problem, edd.schedule, rev1, deadlines, bd1)
    s1 = insights.build_summary(problem, edd, results, rec, deadlines, imp1)
    assert s1.sections[3].points[0] == (
        "Example risk: if WELD-1 stops for 2.0h starting at working hour 3.0, "
        "2 job(s) would be delayed and on-time jobs would change from 100.0% to 66.7%."
    )

    bd2 = Breakdown("WELD-1", 7.0, 3.0)
    rev2 = disruption.replan(problem, edd.schedule, bd2, deadlines)
    imp2 = disruption.assess_impact(problem, edd.schedule, rev2, deadlines, bd2)
    s2 = insights.build_summary(problem, edd, results, rec, deadlines, imp2)
    assert s2.sections[3].points[0] == (
        "Example risk: if WELD-1 stops for 3.0h starting at working hour 7.0, "
        "no job would be delayed."
    )


def test_insights_overdue_and_impossible() -> None:
    problem = _make_problem([("J1", [("Cutting", 10.0)])], [("M1", "Cutting")])

    d_imp = {"J1": 6.0}
    res_imp = advisor.compare_rules(problem, d_imp)
    s_imp = insights.build_summary(
        problem, res_imp[0], res_imp, advisor.recommend(res_imp), d_imp
    )
    assert (
        "J1 cannot finish on time even with no waiting: their work alone is longer than the time available."
        in s_imp.sections[2].points
    )
    assert (
        "Agree a new delivery date with the customers of J1: their work cannot fit before the current deadline."
        in s_imp.sections[4].points
    )

    d_ov = {"J1": -8.0}
    res_ov = advisor.compare_rules(problem, d_ov)
    s_ov = insights.build_summary(
        problem, res_ov[0], res_ov, advisor.recommend(res_ov), d_ov
    )
    assert "J1 were already past due when the plan starts." in s_ov.sections[2].points
    assert not any("cannot finish on time" in p for p in s_ov.sections[2].points)
    assert (
        "Agree a new delivery date with the customers of J1: their work cannot fit before the current deadline."
        in s_ov.sections[4].points
    )


def test_insights_max_listed_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "MAX_LISTED_JOBS", 1)
    problem = _make_problem(
        [("J1", [("Cutting", 3.0)]), ("J2", [("Cutting", 2.0)])],
        [("M1", "Cutting")],
    )
    deadlines = {"J1": 1.0, "J2": 1.0}
    results = advisor.compare_rules(problem, deadlines)
    rec = advisor.recommend(results)
    edd = next(r for r in results if r.rule_name == "EDD")
    summary = insights.build_summary(problem, edd, results, rec, deadlines)
    pts = summary.sections[1].points
    assert "and 1 more late job(s)." in pts
    assert sum(1 for p in pts if "is late by" in p) == 1


def test_insights_invariants_on_sample_data_and_frames() -> None:
    res = validate_all(*load_sample_frames())
    assert res.ok and res.cleaned is not None
    problem = build_problem_data(*res.cleaned)
    plan_start = date.fromisoformat(config.SAMPLE_PLAN_START)
    analysis = pipeline.run_analysis(problem, plan_start)
    valid_job_ids = {j.job_id for j in problem.jobs}

    for sel in analysis.results:
        bd = pipeline.default_breakdown(problem, sel)
        sim = pipeline.simulate(problem, sel, analysis.deadlines, bd)
        for imp in (None, sim.impact):
            s1 = insights.build_summary(
                problem,
                sel,
                analysis.results,
                analysis.recommendation,
                analysis.deadlines,
                imp,
            )
            s2 = insights.build_summary(
                problem,
                sel,
                analysis.results,
                analysis.recommendation,
                analysis.deadlines,
                imp,
            )
            assert s1 == s2
            assert [sec.title for sec in s1.sections] == list(config.SUMMARY_TITLES)
            for sec in s1.sections:
                assert len(sec.points) >= 1
                for pt in sec.points:
                    assert pt and "{" not in pt and "}" not in pt

            assert str(sel.metrics.job_count) in s1.sections[0].points[0]
            for sec_idx in (1, 2):
                for pt in s1.sections[sec_idx].points:
                    for token in pt.replace(",", "").replace("(", "").split():
                        if token.startswith("J") and token[1:].isdigit():
                            assert token in valid_job_ids

            txt = frames.summary_text(s1)
            for sec in s1.sections:
                assert sec.title in txt
                for pt in sec.points:
                    assert pt in txt

    gdf = frames.glossary_frame()
    assert list(gdf.columns) == ["Term", "Meaning"]
    assert len(gdf) == len(config.GLOSSARY)


def test_insights_errors() -> None:
    problem = _make_problem([("J1", [("Cutting", 2.0)])], [("M1", "Cutting")])
    deadlines = {"J1": 10.0}
    results = advisor.compare_rules(problem, deadlines)
    rec = advisor.recommend(results)
    with pytest.raises(ValueError):
        insights.build_summary(problem, results[0], [], rec, deadlines)

    other = advisor.RuleResult("UNKNOWN", results[0].schedule, results[0].metrics, results[0].job_results)
    with pytest.raises(ValueError):
        insights.build_summary(problem, other, results, rec, deadlines)
