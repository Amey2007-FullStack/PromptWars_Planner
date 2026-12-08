import re
from pathlib import Path

import config

_ROOT = Path(__file__).resolve().parent.parent
_README = _ROOT / "README.md"

_EXPECTED_HEADINGS = [
    "Chosen Vertical",
    "Live Application",
    "Problem Identified",
    "Target Audience",
    "Proposed Solution",
    "Approach and Logic",
    "Technology Stack",
    "How It Works",
    "Sample Results",
    "Testing",
    "Security and Privacy",
    "Project Structure",
    "Deployment Instructions",
    "Assumptions and Limitations",
]

_FORBIDDEN_STRINGS = (
    "work in progress",
    "to be added",
    "todo",
    "tbd",
    "lorem",
    "<live_url>",
    "your-app",
)

_PATH_PREFIXES = (
    "app.py",
    "config.py",
    "scheduler/",
    "utils/",
    "ui/",
    "data/",
    "tests/",
)


def test_readme_exists_size_and_headings() -> None:
    assert _README.is_file()
    raw = _README.read_bytes()
    assert len(raw) < 100_000

    text = raw.decode("utf-8")
    lines = text.splitlines()
    assert lines[0] == "# ShopFloor Planner"

    headings = [line[3:].strip() for line in lines if line.startswith("## ")]
    assert headings == _EXPECTED_HEADINGS

    sections = re.split(r"(?m)^## .+$", text)[1:]
    assert len(sections) == len(_EXPECTED_HEADINGS)
    for heading, body in zip(_EXPECTED_HEADINGS, sections):
        assert len(body.strip()) >= 40, f"Section '{heading}' body is too short"


def test_readme_content_and_live_link() -> None:
    text = _README.read_text(encoding="utf-8")
    lower = text.lower()
    for bad in _FORBIDDEN_STRINGS:
        assert bad not in lower, f"Forbidden string '{bad}' found in README.md"

    live_match = re.search(
        r"(?ms)^## Live Application\s+(.*?)(?=^## |\Z)", text
    )
    assert live_match is not None
    link_match = re.search(
        r"\[[^\]]+\]\((https://[^\s)]+\.streamlit\.app/?)\)",
        live_match.group(1),
    )
    assert link_match is not None, "Missing valid .streamlit.app link in Live Application"

    for tab in config.TAB_NAMES:
        assert tab in text
    for rule in config.RULE_NAMES:
        assert rule in text
    for required in ("requirements.txt", "streamlit run app.py", "pytest"):
        assert required in text


def test_readme_no_emojis_and_valid_file_paths() -> None:
    text = _README.read_text(encoding="utf-8")
    for ch in text:
        cp = ord(ch)
        assert cp <= 0x1F000, f"Emoji/symbol code point U+{cp:X} in README.md"
        assert not (0x2600 <= cp <= 0x27BF), f"Symbol U+{cp:X} in README.md"

    stripped_fences = re.sub(r"(?s)```.*?```", "", text)
    for token in re.findall(r"`([^`]+)`", stripped_fences):
        if token.startswith(_PATH_PREFIXES):
            assert (_ROOT / token).exists(), f"Referenced path '{token}' does not exist"
