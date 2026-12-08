from pathlib import Path

from streamlit.testing.v1 import AppTest

import config

_APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


def test_app_default_sample_run() -> None:
    at = AppTest.from_file(_APP_PATH, default_timeout=30)
    at.run()

    assert len(at.exception) == 0
    assert len(at.error) == 0
    assert [tab.label for tab in at.tabs] == list(config.TAB_NAMES)
    assert len([r for r in at.radio if r.label == "Schedule using"]) == 1
    metric_labels = [m.label for m in at.metric]
    assert metric_labels[:6] == [
        "On-time jobs",
        "Late jobs",
        "At-risk jobs",
        "Total lateness",
        "Plan finishes",
        "Machine utilization",
    ]
    for label in config.BREAKDOWN_KPI_LABELS:
        assert label in metric_labels


def test_app_breakdown_and_explanations_interactions() -> None:
    at = AppTest.from_file(_APP_PATH, default_timeout=30)
    at.run()

    sb = next(s for s in at.selectbox if s.label == "Machine that breaks down")
    start_sl = next(s for s in at.slider if s.label == "Breakdown starts at working hour")
    dur_sl = next(s for s in at.slider if s.label == "Breakdown duration (hours)")
    assert start_sl is not None

    other_machine = next(opt for opt in sb.options if opt != sb.value)
    sb.set_value(other_machine)
    dur_sl.set_value(16.0)
    at.run()
    assert len(at.exception) == 0
    assert len(at.error) == 0
    assert len(at.warning) >= 1 and len(at.warning[0].value) > 0

    cb = next(c for c in at.checkbox if c.label == "Include on-time jobs")
    cb.check().run()
    assert len(at.exception) == 0
    assert len(at.error) == 0


def test_app_upload_mode_with_no_files() -> None:
    at = AppTest.from_file(_APP_PATH, default_timeout=30)
    at.run()

    at.sidebar.radio(key="data_source").set_value(config.SOURCE_UPLOAD).run()
    assert len(at.exception) == 0
    assert len(at.error) == 0
    assert len(at.tabs) == 0
    assert any("Upload all three files to continue." in info.value for info in at.info)


def test_app_summary_tab_and_rule_switch() -> None:
    at = AppTest.from_file(_APP_PATH, default_timeout=30)
    at.run()

    assert len(at.exception) == 0
    assert len(at.error) == 0
    assert [tab.label for tab in at.tabs] == list(config.TAB_NAMES)
    assert any(sh.value == "Summary in plain language" for sh in at.subheader)

    next(r for r in at.radio if r.label == "Schedule using").set_value("SPT").run()
    assert len(at.exception) == 0
    assert len(at.error) == 0
