"""The line score, team stats and officials of a real 2026-27 game, against its page and its other tables."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from ncaa_wbb_data_build.build import build_season
from ncaa_wbb_data_build.reshapers import extract_family

RAW_ROOT = str(Path(__file__).parent / "fixtures" / "raw_root_current")
CONTEST = "6607281"


@pytest.fixture
def build(tmp_path: Path):
    return lambda dataset: build_season(dataset, 2027, base=tmp_path, raw_root=RAW_ROOT)


def test_linescore_periods_add_up_to_the_final_score(build):
    line = build("linescore")
    assert line.height == 8
    assert line["period"].unique().sort().to_list() == ["1", "2", "3", "4"]
    totals = line.group_by("team", "home_away", "final").agg(pl.col("points").sum()).sort("home_away")
    assert totals.rows() == [("Lindenwood", "away", 46, 46), ("Colorado St.", "home", 63, 63)]


def test_team_stats_agree_with_the_team_box(build):
    stats = build("team_stats").filter(pl.col("period") == "total")
    row = stats.filter(pl.col("stat") == "PTS").row(0, named=True)
    assert (row["away_team"], row["away_value"], row["home_team"], row["home_value"]) == ("Lindenwood", "46", "Colorado St.", "63")
    box = {r["team"]: r for r in build("team_box").iter_rows(named=True)}
    columns = {"FGM": "fgm", "FGA": "fga", "3FGA": "tpa", "FTA": "fta", "ORebs": "orb", "DRebs": "drb", "AST": "ast"}
    for stat, column in columns.items():
        row = stats.filter(pl.col("stat") == stat).row(0, named=True)
        for side in ("away", "home"):
            assert int(row[f"{side}_value"]) == box[row[f"{side}_team"]][column], (stat, side)


def test_officials_keep_one_type_when_no_game_names_a_role(build):
    crew = build("officials")
    assert crew.height == 3
    assert crew["contest_id"].unique().to_list() == [CONTEST]
    assert crew["official"].is_not_null().all()
    assert crew["role"].is_null().all()
    assert crew.schema["role"] == pl.String


@pytest.mark.parametrize("family", ["linescore", "team_stats", "officials"])
def test_a_game_parsed_before_its_tabs_were_stored_gives_no_rows(family):
    assert extract_family({"contest_id": CONTEST}, family, season=2026, contest_id=CONTEST).height == 0
