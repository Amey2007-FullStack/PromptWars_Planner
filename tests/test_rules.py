import pytest

import config
from scheduler.rules import Candidate, order_candidates


def _sample_candidates() -> list[Candidate]:
    return [
        Candidate("J1", 1, "Cutting", 5.0, priority=3, deadline_h=20.0, remaining_h=10.0),
        Candidate("J2", 1, "Cutting", 2.0, priority=1, deadline_h=25.0, remaining_h=5.0),
        Candidate("J3", 1, "Cutting", 4.0, priority=2, deadline_h=8.0, remaining_h=4.0),
    ]


def test_edd_ordering() -> None:
    ordered = order_candidates("EDD", _sample_candidates(), now=0.0)
    assert [c.job_id for c in ordered] == ["J3", "J1", "J2"]


def test_spt_ordering() -> None:
    ordered = order_candidates("SPT", _sample_candidates(), now=0.0)
    assert [c.job_id for c in ordered] == ["J2", "J3", "J1"]


def test_cr_ordering_with_now_and_negative_ratio() -> None:
    cands = [
        Candidate("J1", 1, "Cutting", 2.0, priority=1, deadline_h=20.0, remaining_h=10.0),  # (20-10)/10 = 1.0
        Candidate("J2", 1, "Cutting", 2.0, priority=1, deadline_h=12.0, remaining_h=4.0),   # (12-10)/4 = 0.5
        Candidate("J3", 1, "Cutting", 2.0, priority=1, deadline_h=6.0, remaining_h=5.0),    # (6-10)/5 = -0.8
    ]
    ordered = order_candidates("CR", cands, now=10.0)
    assert [c.job_id for c in ordered] == ["J3", "J2", "J1"]


def test_smart_ordering_by_individual_weights(monkeypatch: pytest.MonkeyPatch) -> None:
    cands = _sample_candidates()
    # At now=10.0:
    # J1: priority=3, slack=20-10-10=0, remaining=10
    # J2: priority=1, slack=25-10-5=10, remaining=5
    # J3: priority=2, slack=8-10-4=-6, remaining=4
    monkeypatch.setattr(config, "SMART_WEIGHTS", {"priority": 1.0, "slack": 0.0, "remaining": 0.0})
    assert [c.job_id for c in order_candidates("SMART", cands, now=10.0)] == ["J2", "J3", "J1"]

    monkeypatch.setattr(config, "SMART_WEIGHTS", {"priority": 0.0, "slack": 1.0, "remaining": 0.0})
    assert [c.job_id for c in order_candidates("SMART", cands, now=10.0)] == ["J3", "J1", "J2"]

    monkeypatch.setattr(config, "SMART_WEIGHTS", {"priority": 0.0, "slack": 0.0, "remaining": 1.0})
    assert [c.job_id for c in order_candidates("SMART", cands, now=10.0)] == ["J3", "J2", "J1"]


def test_deterministic_tie_breaking_regardless_of_input_order() -> None:
    c1 = Candidate("J02", 1, "Cutting", 3.0, 1, 10.0, 3.0)
    c2 = Candidate("J01", 2, "Cutting", 3.0, 1, 10.0, 3.0)
    c3 = Candidate("J01", 1, "Cutting", 3.0, 1, 10.0, 3.0)

    for rule in config.RULE_NAMES:
        a = order_candidates(rule, [c1, c2, c3], now=0.0)
        b = order_candidates(rule, [c3, c1, c2], now=0.0)
        assert [(c.job_id, c.op_seq) for c in a] == [("J01", 1), ("J01", 2), ("J02", 1)]
        assert a == b


def test_unknown_rule_raises() -> None:
    with pytest.raises(ValueError):
        order_candidates("FIFO", _sample_candidates(), now=0.0)
