from datetime import date, datetime

import pytest

from scheduler.working_calendar import (
    add_working_days,
    deadline_hours,
    hours_from_datetime,
    is_working_day,
    next_working_day,
    to_datetime,
)


def test_is_working_day() -> None:
    assert is_working_day(date(2026, 12, 12)) is True   # Saturday
    assert is_working_day(date(2026, 12, 13)) is False  # Sunday


def test_next_working_day() -> None:
    assert next_working_day(date(2026, 12, 13)) == date(2026, 12, 14)
    assert next_working_day(date(2026, 12, 9)) == date(2026, 12, 9)


def test_add_working_days() -> None:
    assert add_working_days(date(2026, 12, 11), 1) == date(2026, 12, 12)
    assert add_working_days(date(2026, 12, 12), 1) == date(2026, 12, 14)
    assert add_working_days(date(2026, 12, 13), 0) == date(2026, 12, 14)
    with pytest.raises(ValueError):
        add_working_days(date(2026, 12, 11), -1)


def test_deadline_hours_from_wednesday() -> None:
    plan_start = date(2026, 12, 9)
    assert deadline_hours(date(2026, 12, 9), plan_start) == 8.0
    assert deadline_hours(date(2026, 12, 11), plan_start) == 24.0
    assert deadline_hours(date(2026, 12, 12), plan_start) == 32.0
    assert deadline_hours(date(2026, 12, 13), plan_start) == 32.0  # Sunday
    assert deadline_hours(date(2026, 12, 14), plan_start) == 40.0
    assert deadline_hours(date(2026, 12, 15), plan_start) == 48.0
    assert deadline_hours(date(2026, 12, 8), plan_start) == 0.0
    assert deadline_hours(date(2026, 12, 7), plan_start) == -8.0


def test_deadline_hours_sunday_plan_start() -> None:
    assert deadline_hours(date(2026, 12, 14), date(2026, 12, 13)) == 8.0


def test_to_datetime() -> None:
    plan_start = date(2026, 12, 11)  # Friday
    assert to_datetime(0.0, plan_start) == datetime(2026, 12, 11, 8, 0)
    assert to_datetime(5.5, plan_start) == datetime(2026, 12, 11, 13, 30)
    assert to_datetime(8.0, plan_start) == datetime(2026, 12, 12, 8, 0)
    assert to_datetime(8.0, plan_start, is_end=True) == datetime(2026, 12, 11, 16, 0)
    assert to_datetime(16.0, plan_start) == datetime(2026, 12, 14, 8, 0)
    assert to_datetime(16.0, plan_start, is_end=True) == datetime(2026, 12, 12, 16, 0)
    assert to_datetime(0.0, plan_start, is_end=True) == datetime(2026, 12, 11, 8, 0)
    with pytest.raises(ValueError):
        to_datetime(-0.1, plan_start)


def test_hours_from_datetime_and_round_trip() -> None:
    plan_start = date(2026, 12, 11)  # Friday
    assert hours_from_datetime(datetime(2026, 12, 11, 13, 30), plan_start) == 5.5
    assert hours_from_datetime(datetime(2026, 12, 11, 7, 0), plan_start) == 0.0
    assert hours_from_datetime(datetime(2026, 12, 12, 8, 0), plan_start) == 8.0
    assert hours_from_datetime(datetime(2026, 12, 12, 18, 0), plan_start) == 16.0
    assert hours_from_datetime(datetime(2026, 12, 13, 10, 0), plan_start) == 16.0
    assert hours_from_datetime(datetime(2026, 12, 14, 8, 0), plan_start) == 16.0

    with pytest.raises(ValueError):
        hours_from_datetime(datetime(2026, 12, 10, 10, 0), plan_start)

    for x in (0, 3.25, 8, 11.5, 16, 20.75):
        dt = to_datetime(x, plan_start)
        assert hours_from_datetime(dt, plan_start) == x


def _naive_add_working_days(start: date, n: int) -> date:
    from datetime import timedelta

    cur = start
    while not is_working_day(cur):
        cur += timedelta(days=1)
    rem = n
    while rem > 0:
        cur += timedelta(days=1)
        if is_working_day(cur):
            rem -= 1
    return cur


def _naive_deadline_hours(due_date: date, plan_start: date) -> float:
    from datetime import timedelta

    import config

    p = plan_start
    while not is_working_day(p):
        p += timedelta(days=1)
    if due_date >= p:
        cnt = 0
        cur = p
        while cur <= due_date:
            if is_working_day(cur):
                cnt += 1
            cur += timedelta(days=1)
        return float(cnt * config.HOURS_PER_DAY)
    cnt = 0
    cur = due_date + timedelta(days=1)
    while cur < p:
        if is_working_day(cur):
            cnt += 1
        cur += timedelta(days=1)
    return -float(cnt * config.HOURS_PER_DAY) if cnt > 0 else 0.0


@pytest.mark.parametrize(
    "weekdays",
    [(0, 1, 2, 3, 4, 5), (0, 1, 2, 3, 4), (0,), (2, 5)],
)
def test_calendar_equivalence_and_round_trip(
    monkeypatch: pytest.MonkeyPatch, weekdays: tuple[int, ...]
) -> None:
    from datetime import timedelta

    import config

    monkeypatch.setattr(config, "WORKING_WEEKDAYS", weekdays)
    base = date(2026, 12, 1)
    for offset in range(21):
        s = base + timedelta(days=offset)
        for n in range(0, 61, 3):
            assert add_working_days(s, n) == _naive_add_working_days(s, n)

    for ps in (date(2026, 12, 7), date(2026, 12, 9), date(2026, 12, 13)):
        for d_off in range(-10, 15, 2):
            due = ps + timedelta(days=d_off)
            assert deadline_hours(due, ps) == _naive_deadline_hours(due, ps)

        for hrs in (0.0, 2.5, 8.0, 13.75, 24.0):
            dt = to_datetime(hrs, ps)
            assert hours_from_datetime(dt, ps) == hrs


def test_calendar_large_inputs_speed() -> None:
    import time

    import config

    t0 = time.perf_counter()
    # 10**7 working days (~32,000 years) exceeds datetime.date.max (year 9999);
    # 2_000_000 working days (~6,400 years) exercises the same O(1) arithmetic.
    res1 = add_working_days(date(2026, 12, 9), 2_000_000)
    assert res1 > date(2026, 12, 9)
    assert time.perf_counter() - t0 < 0.5

    t1 = time.perf_counter()
    res2 = deadline_hours(
        date.fromisoformat(config.PLAN_DATE_MAX),
        date.fromisoformat(config.PLAN_DATE_MIN),
    )
    assert res2 > 0
    assert time.perf_counter() - t1 < 0.5

    t2 = time.perf_counter()
    res3 = to_datetime(2_000_000.0, date(2026, 12, 9))
    assert res3.year > 2026
    assert time.perf_counter() - t2 < 0.5
