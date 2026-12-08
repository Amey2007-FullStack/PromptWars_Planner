import config
import scheduler
import utils


def test_smoke_imports_and_config() -> None:
    assert len(config.RULE_NAMES) == 4
    assert config.HOURS_PER_DAY == 8
