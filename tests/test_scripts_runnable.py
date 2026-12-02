"""Every evidence script must at least import.

The README and SPEC cite scripts under `scripts/` as the evidence for claims.
`measure_ac8.py` once stopped importing because `core.optimize.search` grew a
required argument, and the failure survived a commit: the claim was still in the
docs, the evidence no longer ran. An import check is the cheapest possible guard
against that, and it catches the whole class (renamed exports, moved constants,
new required parameters at module level).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = sorted((ROOT / "scripts").glob("*.py"))


def _load(path: Path):
    name = f"_evidence_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def test_there_is_at_least_one_evidence_script():
    assert SCRIPTS, "scripts/ is empty; every claim would be unreproducible"


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_script_imports(path: Path):
    module = _load(path)
    # A script with a main() must also expose it, or `python scripts/x.py`
    # would silently do nothing.
    if "main" in (module.__doc__ or "") or path.stem.startswith(
            ("measure_", "audit_", "tier2_", "certification_", "twin_")):
        assert hasattr(module, "main"), f"{path.name} has no main()"
