"""The declared columns match what the builders write from real current games.

``fixtures/raw_root`` is older than the player and team ids the parser now adds,
so this test builds from ``fixtures/raw_root_current``: games as published.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from ncaa_wbb_data_build.build import build_season
from ncaa_wbb_data_build.config import REGISTRY
from ncaa_wbb_data_build.schemas import SCHEMAS

RAW_ROOT = Path(__file__).parent / "fixtures" / "raw_root_current"

# No 2025-26 game has its game page's other tabs stored: these are checked on a 2026-27 game.
SEASON = {"linescore": 2027, "team_stats": 2027, "officials": 2027}


@pytest.mark.parametrize("dataset", list(REGISTRY))
def test_schema_matches_the_build(dataset: str, tmp_path: Path):
    """Same columns, same order, same types. A column that is new, gone or retyped
    fails here: change ``schemas.py``, describe the column, and run ``docs.py``."""
    built = build_season(dataset, SEASON.get(dataset, 2026), base=tmp_path, raw_root=str(RAW_ROOT))
    assert built.height > 0
    declared = pl.Schema(SCHEMAS[dataset])
    assert list(built.schema.items()) == list(declared.items())
