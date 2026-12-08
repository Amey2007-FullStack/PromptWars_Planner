import random
import time
from datetime import date

import config
from scheduler import advisor, disruption, engine, explain, metrics
from scheduler.models import Breakdown, Job, Machine, Operation, ProblemData
from tests import helpers


def _large_problem() -> tuple[ProblemData, dict[str, float]]:
    rng = random.Random(123)
    types = ("Cutting", "Welding", "Drilling", "Painting")
    machines = tuple(
        Machine(f"{mtype[:3].upper()}-{i}", mtype)
        for mtype in types
        for i in range(1, 6)
    )
    due = date(2026, 12, 20)
    jobs = tuple(
        Job(f"J{idx:03d}", "Acme", "Widget", rng.randint(1, 3), due)
        for idx in range(1, config.MAX_JOBS + 1)
    )
    ops = tuple(
        Operation(f"J{idx:03d}", seq, rng.choice(types), float(rng.randint(1, 8)))
        for idx in range(1, config.MAX_JOBS + 1)
        for seq in range(1, 6)
    )
    deadlines = {f"J{idx:03d}": float(rng.randint(20, 120)) for idx in range(1, config.MAX_JOBS + 1)}
    return ProblemData(jobs, ops, machines), deadlines


def test_large_problem_performance() -> None:
    problem, deadlines = _large_problem()
    assert len(problem.jobs) == config.MAX_JOBS
    assert len(problem.operations) <= config.MAX_OPERATIONS

    total_t0 = time.perf_counter()

    t0 = time.perf_counter()
    schedules = {r: engine.build_schedule(problem, r, deadlines) for r in config.RULE_NAMES}
    t_build = time.perf_counter() - t0

    t0 = time.perf_counter()
    _ = metrics.summarize(problem, schedules["EDD"], deadlines)
    t_metrics = time.perf_counter() - t0

    t0 = time.perf_counter()
    comp = advisor.compare_rules(problem, deadlines)
    _ = advisor.recommend(comp)
    t_advisor = time.perf_counter() - t0

    t0 = time.perf_counter()
    bd = Breakdown("CUT-1", 10.0, 8.0)
    _ = disruption.replan_all_rules(problem, schedules["EDD"], bd, deadlines)
    t_replan = time.perf_counter() - t0

    t0 = time.perf_counter()
    _ = engine.schedule_to_records(schedules["EDD"], date(2026, 12, 9))
    t_records = time.perf_counter() - t0

    t0 = time.perf_counter()
    _ = explain.explain_jobs(problem, schedules["EDD"], deadlines)
    t_explain = time.perf_counter() - t0

    total = time.perf_counter() - total_t0
    print(
        f"\n[perf] total={total:.3f}s | build_4={t_build:.3f}s | metrics={t_metrics:.3f}s | "
        f"advisor={t_advisor:.3f}s | replan_4={t_replan:.3f}s | records={t_records:.3f}s | explain={t_explain:.3f}s"
    )
    assert total < 30.0
    helpers.assert_valid_schedule(problem, schedules["EDD"])


def test_long_operations_to_records_performance() -> None:
    problem = ProblemData(
        jobs=(Job("J001", "Acme", "Widget", 1, date(2026, 12, 20)),),
        operations=tuple(
            Operation("J001", seq, "Cutting", config.MAX_DURATION_HOURS)
            for seq in range(1, 6)
        ),
        machines=(Machine("CUT-1", "Cutting"),),
    )
    sched = engine.build_schedule(problem, "EDD", {"J001": 500.0})
    t0 = time.perf_counter()
    records = engine.schedule_to_records(sched, date(2026, 12, 9))
    elapsed = time.perf_counter() - t0
    print(f"\n[perf] long_ops_records={elapsed:.4f}s")
    assert elapsed < 2.0
    assert records[-1]["end"] > records[0]["start"]
