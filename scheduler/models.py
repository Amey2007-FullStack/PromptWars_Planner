"""Data models for jobs, operations, machines, and problem instances."""

from dataclasses import dataclass
from datetime import date

import config


@dataclass(frozen=True)
class Job:
    """A customer order with a priority and due date."""

    job_id: str
    customer: str
    product: str
    priority: int
    due_date: date


@dataclass(frozen=True)
class Operation:
    """A single manufacturing step belonging to a job."""

    job_id: str
    op_seq: int
    machine_type: str
    duration_hours: float


@dataclass(frozen=True)
class Machine:
    """A physical machine on the shop floor."""

    machine_id: str
    machine_type: str


@dataclass(frozen=True)
class ProblemData:
    """Validated collection of jobs, operations, and machines."""

    jobs: tuple[Job, ...]
    operations: tuple[Operation, ...]
    machines: tuple[Machine, ...]

    def operations_for(self, job_id: str) -> tuple[Operation, ...]:
        """Return operations for the given job sorted by op_seq."""
        matching = [op for op in self.operations if op.job_id == job_id]
        return tuple(sorted(matching, key=lambda op: op.op_seq))

    def machines_of_type(self, machine_type: str) -> tuple[Machine, ...]:
        """Return machines of the given type sorted by machine_id."""
        matching = [m for m in self.machines if m.machine_type == machine_type]
        return tuple(sorted(matching, key=lambda m: m.machine_id))

    def machine_types(self) -> tuple[str, ...]:
        """Return a sorted tuple of distinct machine types."""
        return tuple(sorted({m.machine_type for m in self.machines}))


@dataclass(frozen=True)
class ScheduledOperation:
    """An operation assigned to a specific machine and working-hour window."""

    job_id: str
    op_seq: int
    machine_id: str
    machine_type: str
    start_h: float
    end_h: float

    @property
    def duration_h(self) -> float:
        """Return the operation duration in working hours."""
        return round(self.end_h - self.start_h, config.TIME_PRECISION)


@dataclass(frozen=True)
class Schedule:
    """Complete deterministic schedule produced under a dispatching rule."""

    rule_name: str
    operations: tuple[ScheduledOperation, ...]

    @property
    def makespan_h(self) -> float:
        """Return the largest end_h across all scheduled operations, or 0.0 if empty."""
        if not self.operations:
            return 0.0
        return max(op.end_h for op in self.operations)

    def job_finish_h(self, job_id: str) -> float:
        """Return the end_h of the given job's last operation."""
        job_ops = [op for op in self.operations if op.job_id == job_id]
        if not job_ops:
            raise KeyError(f"Job '{job_id}' has no scheduled operations.")
        return max(op.end_h for op in job_ops)

    def job_ids(self) -> tuple[str, ...]:
        """Return a sorted tuple of distinct job_ids in the schedule."""
        return tuple(sorted({op.job_id for op in self.operations}))


@dataclass(frozen=True)
class Breakdown:
    """A machine downtime window in working hours."""

    machine_id: str
    start_h: float
    duration_h: float

    @property
    def end_h(self) -> float:
        """Return the working-hour end of the breakdown window."""
        return round(self.start_h + self.duration_h, config.TIME_PRECISION)
