"""Working calendar mapping between internal working hours and real datetimes."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

import config


def is_working_day(d: date) -> bool:
    """Return True if date d is a configured working weekday."""
    return d.weekday() in config.WORKING_WEEKDAYS


def next_working_day(d: date) -> date:
    """Return d if it is a working day, otherwise the next working day."""
    current = d
    while not is_working_day(current):
        current += timedelta(days=1)
    return current


def add_working_days(start: date, n: int) -> date:
    """Roll start to a working day and advance by n working days in O(1) time."""
    if n < 0:
        raise ValueError(f"n must be >= 0 (got {n}).")
    current = next_working_day(start)
    per_week = len(config.WORKING_WEEKDAYS)
    weeks, remaining = divmod(n, per_week)
    current += timedelta(days=7 * weeks)
    while remaining > 0:
        current += timedelta(days=1)
        if is_working_day(current):
            remaining -= 1
    return current


def _count_working_days(start_inclusive: date, end_exclusive: date) -> int:
    """Count working days in [start_inclusive, end_exclusive) using whole weeks."""
    if end_exclusive <= start_inclusive:
        return 0
    total_days = (end_exclusive - start_inclusive).days
    weeks, remainder = divmod(total_days, 7)
    count = weeks * len(config.WORKING_WEEKDAYS)
    current = start_inclusive + timedelta(days=7 * weeks)
    for _ in range(remainder):
        if is_working_day(current):
            count += 1
        current += timedelta(days=1)
    return count


def deadline_hours(due_date: date, plan_start: date) -> float:
    """Return the working-hour offset for the end of due_date's working day."""
    plan_day = next_working_day(plan_start)
    if due_date >= plan_day:
        count = _count_working_days(plan_day, due_date + timedelta(days=1))
        return float(count * config.HOURS_PER_DAY)

    count = _count_working_days(due_date + timedelta(days=1), plan_day)
    return -float(count * config.HOURS_PER_DAY) if count > 0 else 0.0


def to_datetime(hours: float, plan_start: date, is_end: bool = False) -> datetime:
    """Convert working hours from plan_start into a real datetime."""
    rounded_h = round(hours, config.TIME_PRECISION)
    if rounded_h < 0:
        raise ValueError(f"hours must be >= 0 (got {hours}).")

    plan_day = next_working_day(plan_start)
    hpd = config.HOURS_PER_DAY
    day_index = math.floor(rounded_h / hpd)
    offset = round(rounded_h - day_index * hpd, config.TIME_PRECISION)

    if is_end and rounded_h > 0 and offset == 0.0:
        day_index -= 1
        offset = float(hpd)

    target_date = add_working_days(plan_day, day_index)
    shift_start = datetime.combine(target_date, time(hour=config.SHIFT_START_HOUR))
    return shift_start + timedelta(hours=offset)


def hours_from_datetime(dt: datetime, plan_start: date) -> float:
    """Convert a real datetime back to working hours from plan_start."""
    plan_day = next_working_day(plan_start)
    dt_date = dt.date()
    if dt_date < plan_day:
        raise ValueError(
            f"datetime date {dt_date} is before plan start working day {plan_day}."
        )

    working_days_before = _count_working_days(plan_day, dt_date)
    total_hours = float(working_days_before * config.HOURS_PER_DAY)
    if is_working_day(dt_date):
        into_shift = (
            dt.hour
            + dt.minute / 60.0
            + dt.second / 3600.0
            - config.SHIFT_START_HOUR
        )
        clamped = max(0.0, min(float(config.HOURS_PER_DAY), into_shift))
        total_hours += clamped

    return round(total_hours, config.TIME_PRECISION)
