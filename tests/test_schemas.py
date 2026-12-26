"""The declared columns match what the builders write from a real 2025-26 game.

``fixtures/raw_root`` is older than the player and team ids the parser now adds,
so this test builds from ``fixtures/raw_root_current``: one game as published.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from ncaa_wbb_data_build.build import build_season
from ncaa_wbb_data_build.config import REGISTRY
from ncaa_wbb_data_build.schemas import SCHEMAS

RAW_ROOT = Path(__file__).parent / "fixtures" / "raw_root_current"


@pytest.mark.parametrize("dataset", list(REGISTRY))
def test_schema_matches_the_build(dataset: str, tmp_path: Path):
    """Same columns, same order, same types. A column that is new, gone or retyped
    fails here: change ``schemas.py``, describe the column, and run ``docs.py``."""
    built = build_season(dataset, 2026, base=tmp_path, raw_root=str(RAW_ROOT))
    assert built.height > 0
    declared = pl.Schema(SCHEMAS[dataset])
    assert list(built.schema.items()) == list(declared.items())
