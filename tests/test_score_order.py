import copy
import gzip
import json
from collections import Counter
from pathlib import Path

import polars as pl
import pytest

from ncaa_wbb_data_build.derived import matchup_stints, schedule
from ncaa_wbb_data_build.reshapers import extract_family
from ncaa_wbb_data_build.score_order import orient_possessions, orient_scores

FIXTURES = Path(__file__).parent / "fixtures"
RAW = FIXTURES / "raw_root" / "wbb" / "json"
SWAPPED, MIXED = "6652879", "891763"
RIGHT = sorted(p.stem for p in RAW.glob("*.json"))


def _game(cid: str) -> dict:
    if cid in (SWAPPED, MIXED):
        return json.loads(
            gzip.decompress((FIXTURES / "score_order" / f"{cid}.json.gz").read_bytes())
        )
    return json.loads((RAW / f"{cid}.json").read_text())


def _points(rows: list[dict]) -> tuple[int, int]:
    """What the made shots add up to, (home, away): the score nothing on the page's Score cell can change."""
    pts: Counter = Counter()
    for r in rows:
        if r["event_result"] == "made":
            pts[r["event_team"]] += int(r["shot_value"] or 0)
    return pts[rows[0]["home"]], pts[rows[0]["away"]]


def _final(rows: list[dict]) -> tuple[int, int]:
    return max(r["home_score"] or 0 for r in rows), max(
        r["away_score"] or 0 for r in rows
    )


def _falls(rows: list[dict], col: str) -> list[tuple[dict, dict]]:
    return [(a, b) for a, b in zip(rows, rows[1:]) if b[col] < a[col]]


def test_a_swapped_game_is_put_right_and_the_raw_rows_are_not_touched():
    game = _game(SWAPPED)
    rows, before = game["pbp"], copy.deepcopy(game["pbp"])
    out = orient_scores(rows)

    assert _final(rows) == (61, 59) and _points(rows) == (59, 61)
    assert _final(out) == (59, 61)
    assert [(r["home_score"], r["away_score"]) for r in out] == [
        (r["away_score"], r["home_score"]) for r in rows
    ]
    assert rows == before
    keep = [k for k in rows[0] if k not in ("home_score", "away_score")]
    assert [[r[k] for k in keep] for r in out] == [[r[k] for k in keep] for r in rows]


@pytest.mark.parametrize("cid", RIGHT)
def test_a_right_game_is_returned_as_it_is(cid):
    rows = _game(cid)["pbp"]
    assert orient_scores(rows) is rows
    assert _final(rows) == _points(rows)


def test_only_the_wrong_group_of_a_mixed_game_changes():
    rows = _game(MIXED)["pbp"]
    out = orient_scores(rows)

    for old, new in zip(rows, out, strict=True):
        pair = (old["home_score"], old["away_score"])
        want = pair if old["event_result"] == "made" else pair[::-1]
        assert (new["home_score"], new["away_score"]) == want
    assert _final(out) == _points(rows)
    # The running score is read off the posted scores in this game, so it fell back and forth between the teams.
    # What is left is the page's own order within one second.
    for col in ("home_running_score", "away_running_score"):
        assert len(_falls(rows, col)) > 25
        assert all(a["game_seconds"] == b["game_seconds"] for a, b in _falls(out, col))
    wrong = [sum(r["score_rebuilt_flag"] for r in x) for x in (rows, out)]
    assert wrong == [329, 19]


@pytest.mark.parametrize("cid", [SWAPPED, MIXED])
def test_running_it_twice_changes_nothing_more(cid):
    out = orient_scores(_game(cid)["pbp"])
    assert orient_scores(out) is out


@pytest.mark.parametrize("cid", [SWAPPED, MIXED])
def test_the_published_files_use_it(cid):
    game = _game(cid)
    pbp = extract_family(game, "pbp", season=2025, contest_id=cid)
    row = schedule([game], 2025).row(0, named=True)

    assert (pbp["home_score"].max(), pbp["away_score"].max()) == _points(game["pbp"])
    assert (row["home_score"], row["away_score"]) == _points(game["pbp"])


@pytest.mark.parametrize("cid", [SWAPPED, MIXED])
def test_the_stints_add_up_to_the_final_score(cid):
    game = _game(cid)
    stints = matchup_stints([game], 2026).select(pl.col("home_pts", "away_pts"))
    # a stint ends with the score of its last row, and needs ten named players on the floor
    floor = [
        r
        for r in orient_scores(game["pbp"])
        if all(r[f"{side}_{i}"] for side in ("home", "away") for i in range(1, 6))
    ]

    assert stints.sum().row(0) == (floor[-1]["home_score"], floor[-1]["away_score"])
    assert min(stints.min().row(0)) >= 0


@pytest.mark.parametrize("cid", [SWAPPED, MIXED])
def test_the_possessions_start_from_the_same_scores(cid):
    game = _game(cid)
    sides = ("home_score", "away_score")
    first: dict = {}
    for r in orient_scores(game["pbp"]):
        first.setdefault(r["poss_num"], tuple(r[c] for c in sides))
    before = copy.deepcopy(game["possessions"])
    out = orient_possessions(game["possessions"], game["pbp"])

    assert [tuple(p[c] for c in sides) for p in out] == [
        first[p["poss_num"]] for p in before
    ]
    assert out != before and game["possessions"] == before
    keep = [k for k in before[0] if k not in sides]
    assert [[p[k] for k in keep] for p in out] == [[p[k] for k in keep] for p in before]
    frame = extract_family(game, "possessions", season=2025, contest_id=cid)
    assert frame.select(sides).rows() == [tuple(p[c] for c in sides) for p in out]


def test_the_possessions_of_a_right_game_are_returned_as_they_are():
    game = _game(RIGHT[0])
    assert orient_possessions(game["possessions"], game["pbp"]) is game["possessions"]


def test_no_rows_and_no_scores():
    assert orient_scores([]) == []
    blank = [
        {**r, "home_score": None, "away_score": None} for r in _game(SWAPPED)["pbp"]
    ]
    assert orient_scores(blank) is blank
