import random

import pytest

import config
from scheduler import advisor, disruption, engine, explain, metrics
from scheduler.models import Breakdown
from tests import helpers


@pytest.mark.parametrize("seed", range(40))
def test_randomized_end_to_end(seed: int) -> None:
    problem, deadlines = helpers.random_problem(seed)
    total_planned_h = sum(op.duration_hours for op in problem.operations)
    rng = random.Random(seed)

    for rule in config.RULE_NAMES:
        sched1 = engine.build_schedule(problem, rule, deadlines)
        sched2 = engine.build_schedule(problem, rule, deadlines)
        assert sched1 == sched2
        helpers.assert_valid_schedule(problem, sched1)

        summary = metrics.summarize(problem, sched1, deadlines)
        jr = metrics.job_results(problem, sched1, deadlines)
        assert summary.met_deadline_count + summary.late_count == summary.job_count
        assert summary.late_count == sum(1 for r in jr if r.status == config.STATUS_LATE)
        assert summary.total_tardiness_h == pytest.approx(sum(r.tardiness_h for r in jr))

        m_loads = metrics.machine_loads(problem, sched1)
        assert all(0.0 <= m.utilization <= 1.0 for m in m_loads)
        assert sum(m.busy_h for m in m_loads) == pytest.approx(total_planned_h)
        assert all(w.wait_h >= 0.0 for w in metrics.operation_waits(sched1))

        exps1 = explain.explain_jobs(problem, sched1, deadlines)
        exps2 = explain.explain_jobs(problem, sched1, deadlines)
        assert exps1 == exps2
        assert len(exps1) == summary.late_count + summary.at_risk_count
        assert all(e.headline.startswith(e.job_id) for e in exps1)

    comp = advisor.compare_rules(problem, deadlines)
    assert len(comp) == 4
    assert all(len(r.schedule.operations) == len(problem.operations) for r in comp)
    rec1 = advisor.recommend(comp)
    rec2 = advisor.recommend(comp)
    assert rec1 == rec2
    best_key = min(
        (r.metrics.late_count, r.metrics.total_tardiness_h, r.metrics.makespan_h)
        for r in comp
    )
    best_m = next(r.metrics for r in comp if r.rule_name == rec1.best_rule)
    assert (best_m.late_count, best_m.total_tardiness_h, best_m.makespan_h) == best_key

    baseline = comp[0].schedule
    m_choice = rng.choice(problem.machines).machine_id
    start_h = round(rng.uniform(0.0, baseline.makespan_h) * 2.0) / 2.0
    dur_h = rng.choice([0.5 * i for i in range(1, 25)])
    bd = Breakdown(machine_id=m_choice, start_h=start_h, duration_h=dur_h)

    rev = disruption.replan(problem, baseline, bd, deadlines)
    helpers.assert_valid_replan(problem, baseline, rev, bd)

    rep_all = disruption.replan_all_rules(problem, baseline, bd, deadlines)
    assert len(rep_all) == 4
    for r in rep_all:
        helpers.assert_valid_replan(problem, baseline, r.schedule, bd)

    impact = disruption.assess_impact(problem, baseline, rev, deadlines, bd)
    jc_map = {c.job_id: c for c in impact.job_changes}
    assert all(jc_map[jid].delay_h > 0 for jid in impact.delayed_jobs)
    assert all(
        jc_map[jid].baseline_status != config.STATUS_LATE
        and jc_map[jid].revised_status == config.STATUS_LATE
        for jid in impact.newly_late
    )
    imp_exp = explain.explain_impact(impact)
    assert len(imp_exp.summary) > 0
