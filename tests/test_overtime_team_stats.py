"""Overtime rows of the team stats, on a real three-overtime game as it was parsed before the fix.

The fixture is the ``team_stats`` of ``wbb/json/6651446.json.gz`` in ncaa-wbb-hoops-raw, unedited.
"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl

from ncaa_wbb_data_build.reshapers import extract_family

CONTEST = "6651446"
FIXTURE = Path(__file__).parent / "fixtures" / "overtime" / f"{CONTEST}.json"
OVERTIMES = ["1stOT", "2ndOT", "3rdOT"]
PERIODS = ["1st Period", "2nd Period", "3rd Period", "4th Period"]


def _extract(final: dict) -> pl.DataFrame:
    return extract_family(final, "team_stats", season=2027, contest_id=CONTEST)


def test_overtime_rows_go_back_under_their_stat():
    final = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert {r["stat"] for r in final["team_stats"]} >= set(OVERTIMES)  # the fault, as stored
    stats = _extract(final)
    assert stats.height == len(final["team_stats"])
    assert not stats["stat"].str.contains("OT$").any()
    assert stats.select("stat", "period").is_unique().all()
    points = stats.filter(pl.col("stat") == "PTS")
    assert points["period"].to_list() == ["total", *PERIODS, *OVERTIMES]
    values = points.select("period", pl.col("away_value", "home_value").cast(pl.Int64))
    assert values.row(0)[1:] == (89, 93)
    assert values[1:].select("away_value", "home_value").sum().row(0) == (89, 93)


def test_rows_from_the_fixed_parser_are_unchanged():
    fixed = _extract(json.loads(FIXTURE.read_text(encoding="utf-8")))
    again = _extract({"contest_id": CONTEST, "team_stats": fixed.to_dicts()})
    assert again.equals(fixed)
