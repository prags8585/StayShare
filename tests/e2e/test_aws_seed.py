"""The production seed guard must release its read locks before initializing tables."""
import importlib.util
import runpy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("counts,loads,refuses", [([0, 0, 0, 0], True, False),
                                                  ([60, 150, 500, 100], False, False),
                                                  ([1, 0, 0, 0], False, True)])
def test_seed_guard_releases_transaction(monkeypatch, counts, loads, refuses):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(n,) for n in counts]
    seed = SimpleNamespace(mysql_conn=lambda: conn)
    seed.main = MagicMock(side_effect=lambda: conn.rollback.assert_called_once())
    spec = SimpleNamespace(loader=SimpleNamespace(exec_module=lambda module: None))
    monkeypatch.setattr(importlib.util, "spec_from_file_location", lambda *a: spec)
    monkeypatch.setattr(importlib.util, "module_from_spec", lambda *a: seed)
    monkeypatch.setenv("DEMO_PASSWORD", "test-password")
    if refuses:
        with pytest.raises(RuntimeError, match="refusing destructive reseed"):
            runpy.run_path(str(ROOT / "deploy/aws/seed_once.py"))
    else:
        runpy.run_path(str(ROOT / "deploy/aws/seed_once.py"))
    assert seed.main.called == loads
    conn.close.assert_called_once()
