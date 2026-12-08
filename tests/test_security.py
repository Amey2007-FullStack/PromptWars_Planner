import ast
import re
from pathlib import Path

import config

_ROOT = Path(__file__).resolve().parent.parent
_FORBIDDEN_MODULES = {"requests", "urllib", "http", "socket", "subprocess", "pickle", "ftplib"}
_FORBIDDEN_CALLS = {"eval", "exec", "compile"}
_SECRET_RE = re.compile(r"(?i)(api[_-]?key|secret|passwd|password|token)\s*=\s*['\"][^'\"]+['\"]")
_SKIP_DIRS = {".git", "venv", ".venv", "env", "__pycache__", ".pytest_cache"}


def _source_files() -> list[Path]:
    files = [_ROOT / "app.py", _ROOT / "config.py"]
    for pkg in ("scheduler", "utils", "ui"):
        files.extend(sorted((_ROOT / pkg).glob("*.py")))
    return files


def _imported_roots(tree: ast.AST) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_architecture_import_boundaries() -> None:
    for path in _source_files():
        rel = path.relative_to(_ROOT).as_posix()
        imports = _imported_roots(ast.parse(path.read_text(encoding="utf-8")))
        if rel.startswith("scheduler/"):
            assert "streamlit" not in imports, f"{rel} must not import streamlit"
            assert "pandas" not in imports, f"{rel} must not import pandas"
        if rel.startswith("utils/"):
            assert "streamlit" not in imports, f"{rel} must not import streamlit"
        if rel in ("ui/charts.py", "ui/frames.py", "ui/pipeline.py"):
            assert "streamlit" not in imports, f"{rel} must not import streamlit"


def test_safe_code_no_dangerous_imports_or_calls() -> None:
    for path in _source_files():
        text = path.read_text(encoding="utf-8")
        assert "unsafe_allow_html" not in text, f"unsafe_allow_html found in {path.name}"
        tree = ast.parse(text)
        imports = _imported_roots(tree)
        bad = imports & _FORBIDDEN_MODULES
        assert not bad, f"Forbidden import(s) {bad} in {path.name}"

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
                    raise AssertionError(f"Forbidden call {node.func.id} in {path.name}")
                if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr == "system"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "os"
                ):
                    raise AssertionError(f"Forbidden os.system call in {path.name}")


def test_no_secrets_and_gitignore_entries() -> None:
    for path in _ROOT.rglob("*"):
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if path.is_file():
            assert path.name not in {".env", "secrets.toml"}, f"Secret file found: {path}"
            assert path.suffix not in {".pem", ".key"}, f"Key file found: {path}"

    for path in _source_files():
        text = path.read_text(encoding="utf-8")
        assert not _SECRET_RE.search(text), f"Potential hardcoded secret in {path.name}"

    gi_lines = {
        line.strip()
        for line in (_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for required in (".env", ".streamlit/secrets.toml", "__pycache__/", "venv/"):
        assert required in gi_lines, f"Missing {required} in .gitignore"


def test_repo_hygiene_and_sample_data_sizes() -> None:
    req_lines = [
        line.strip()
        for line in (_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(req_lines) == 4
    pkgs = {line.split("==")[0].strip().lower() for line in req_lines if "==" in line}
    assert pkgs == {"streamlit", "pandas", "plotly", "pytest"}

    total_bytes = 0
    for path in _ROOT.rglob("*"):
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if path.is_file():
            size = path.stat().st_size
            assert size <= 1_000_000, f"File exceeds 1 MB: {path}"
            total_bytes += size
    assert total_bytes < 10_000_000

    cfg_toml = _ROOT / ".streamlit" / "config.toml"
    assert cfg_toml.is_file()
    assert "maxUploadSize" in cfg_toml.read_text(encoding="utf-8")

    csv_total = 0
    for rel_csv in config.SAMPLE_FILES.values():
        p = _ROOT / rel_csv
        assert p.is_file()
        csv_total += p.stat().st_size
    assert csv_total < 50_000
