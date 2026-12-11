"""Tests for build.py -- build_season driver, hermetic (real fixtures, no network)."""

import json
from pathlib import Path

import polars as pl
import pytest

from ncaa_wbb_data_build import reshapers
from ncaa_wbb_data_build.build import build_season

RAW_ROOT = Path(__file__).parent / "fixtures" / "raw_root"
JSON_DIR = RAW_ROOT / "wbb" / "json"


def _fixture_family_height(family: str) -> int:
    total = 0
    for p in JSON_DIR.glob("*.json"):
        final = json.loads(p.read_text(encoding="utf-8"))
        total += len(final.get(family) or [])
    return total


def test_build_season_pbp_direct(tmp_path: Path):
    out = build_season("pbp", 2025, base=tmp_path, raw_root=RAW_ROOT)

    assert out.height == _fixture_family_height("pbp")
    assert out.select("contest_id").n_unique() == 4
    assert out.schema["contest_id"] == pl.Utf8
    assert (out.get_column("season") == 2025).all()

    pq = tmp_path / "wbb" / "pbp" / "parquet" / "ncaa_wbb_pbp_2025.parquet"
    assert pq.exists()
    assert pl.read_parquet(pq).height == out.height


def test_build_season_shots_direct(tmp_path: Path):
    out = build_season("shots", 2025, base=tmp_path, raw_root=RAW_ROOT)

    assert out.height == _fixture_family_height("shots")

    pq = tmp_path / "wbb" / "shots" / "parquet" / "ncaa_wbb_shots_2025.parquet"
    assert pq.exists()
    assert pl.read_parquet(pq).height == out.height


def test_build_season_schedule_derived(tmp_path: Path):
    out = build_season("schedule", 2025, base=tmp_path, raw_root=RAW_ROOT)

    assert out.height == 4
    pq = tmp_path / "wbb" / "schedule" / "parquet" / "ncaa_wbb_schedule_2025.parquet"
    assert pq.exists()


def test_build_season_team_ids_derived(tmp_path: Path):
    out = build_season("team_ids", 2025, base=tmp_path, raw_root=RAW_ROOT)

    assert out.height > 300
    pq = tmp_path / "wbb" / "team_ids" / "parquet" / "ncaa_wbb_team_ids_2025.parquet"
    assert pq.exists()


def test_build_season_no_contest_ids_returns_empty_and_writes_nothing(tmp_path: Path):
    out = build_season("pbp", 1999, base=tmp_path, raw_root=RAW_ROOT)

    assert out.height == 0
    assert not (tmp_path / "wbb" / "pbp").exists()


def test_build_season_contest_id_is_sorted(tmp_path: Path):
    """Locks in the DIRECT-path contest_id sort in build._build_direct."""
    out = build_season("pbp", 2025, base=tmp_path, raw_root=RAW_ROOT)

    assert out.get_column("contest_id").is_sorted()


def test_build_season_skips_one_bad_game_not_whole_season(tmp_path: Path, monkeypatch):
    """A game whose extract_family raises must be skipped, not abort the season."""
    bad_cid = next(p.stem for p in JSON_DIR.glob("*.json"))
    real_extract = reshapers.extract_family

    def _flaky_extract(final, family, **kwargs):
        if kwargs.get("contest_id") == bad_cid:
            raise ValueError("simulated extract failure")
        return real_extract(final, family, **kwargs)

    monkeypatch.setattr(reshapers, "extract_family", _flaky_extract)

    out = build_season("pbp", 2025, base=tmp_path, raw_root=RAW_ROOT)

    good_games_height = _fixture_family_height("pbp") - len(
        json.loads((JSON_DIR / f"{bad_cid}.json").read_text(encoding="utf-8")).get(
            "pbp"
        )
        or []
    )
    assert out.height == good_games_height
    assert bad_cid not in out.get_column("contest_id").to_list()


def test_build_season_refuses_a_season_where_most_games_fail(tmp_path: Path, monkeypatch):
    """Past the failure limit the season raises before anything is written, not publishes a hole."""

    def _broken_extract(final, family, **kwargs):
        raise ValueError("simulated systematic failure")

    monkeypatch.setattr(reshapers, "extract_family", _broken_extract)
    with pytest.raises(RuntimeError, match="games failed to extract"):
        build_season("pbp", 2025, base=tmp_path, raw_root=RAW_ROOT)
    assert not any(tmp_path.rglob("*.parquet"))


@pytest.mark.parametrize("bad", ["0.5%", "nan", "-0.1", "2"])
def test_a_bad_failure_fraction_fails_before_the_loop(tmp_path: Path, monkeypatch, bad):
    monkeypatch.setenv("NCAA_BUILD_MAX_FAILED_FRACTION", bad)
    monkeypatch.setattr(reshapers, "extract_family", lambda *a, **k: pytest.fail("the loop ran"))
    with pytest.raises(ValueError, match="NCAA_BUILD_MAX_FAILED_FRACTION"):
        build_season("pbp", 2025, base=tmp_path, raw_root=RAW_ROOT)


# --- NM-0064: the NBA release's names on the pbp and the possessions (sportsdataverse-py ncaa_*_canonical) ---


@pytest.fixture()
def id_root(tmp_path: Path) -> Path:
    """The fixture games with the ESPN team ids and on-floor player ids a current parse carries.

    The committed fixture predates those columns (every real season 2011-2027 has them); ids are injected
    deterministically: 1001/1002 for the home/away team, a player's id from the sorted names of the game.
    """
    import shutil

    root = tmp_path / "id_root"
    shutil.copytree(RAW_ROOT, root)
    for p in sorted((root / "wbb" / "json").glob("*.json")):
        final = json.loads(p.read_text(encoding="utf-8"))
        names = sorted(
            {r[f"{s}_{n}"] for fam in ("pbp", "possessions") for r in final.get(fam) or []
             for s in ("home", "away") for n in range(1, 6) if r.get(f"{s}_{n}")}
        )
        pid = {name: 500000 + i for i, name in enumerate(names)}
        for fam in ("pbp", "possessions"):
            for r in final.get(fam) or []:
                r["home_espn_team_id"], r["away_espn_team_id"] = "1001", "1002"
                for s in ("home", "away"):
                    for n in range(1, 6):
                        r[f"{s}_{n}_player_id"] = pid.get(r.get(f"{s}_{n}"))
        p.write_text(json.dumps(final), encoding="utf-8")
    return root

_PBP_CANON = {
    "order_index": pl.Int64,
    "possession_number": pl.Int64,
    "seconds_remaining": pl.Float64,
    "home_team_id": pl.Int64,
    "away_team_id": pl.Int64,
    "offense_team_id": pl.Int64,
    "defense_team_id": pl.Int64,
    "is_home_offense": pl.Boolean,
    # NCAA player ids are text (the release's {home,away}_n_player_id)
    **{f"{side}_player_{n}_id": pl.Utf8 for side in ("off", "def") for n in range(1, 6)},
}
_POSS_CANON = (
    "game_id",
    "possession_number",
    "home_team_id",
    "away_team_id",
    "is_home_offense",
    "start_order_index",
    "end_order_index",
    "start_score_off",
    "start_score_def",
    "duration_seconds",
    "points",
    "fg2a",
    "tov",
    "off_player_1_id",
    "def_player_5_id",
)
#: published possessions columns the canonical step would retype; the build keeps their released dtypes
_KEPT = ("is_assisted", "is_transition", "is_garbage_time")


def _release_possessions(root: Path) -> pl.DataFrame:
    """The possessions as the reshaper alone builds them (the release before NM-0064)."""
    frames = []
    for p in sorted((root / "wbb" / "json").glob("*.json")):
        final = json.loads(p.read_text(encoding="utf-8"))
        frames.append(reshapers.extract_family(final, "possessions", season=2025, contest_id=p.stem))
    return pl.concat([f for f in frames if f.height], how="diagonal_relaxed")


def test_pbp_carries_the_canonical_columns(id_root: Path, tmp_path: Path):
    out = build_season("pbp", 2025, base=tmp_path, raw_root=id_root)

    assert out.height == _fixture_family_height("pbp")
    for col, dtype in _PBP_CANON.items():
        assert out.schema[col] == dtype, col
    # order_index is 1..n within each contest, in the release's row order
    per_game = out.group_by("contest_id").agg(
        pl.col("order_index").first().alias("first"),
        (pl.col("order_index").diff().drop_nulls() == 1).all().alias("steps"),
        pl.len().alias("n"),
        pl.col("order_index").max().alias("last"),
    )
    assert (per_game["first"] == 1).all() and per_game["steps"].all()
    assert (per_game["n"] == per_game["last"]).all()
    assert out["home_team_id"].null_count() == 0
    assert out["off_player_1_id"].is_not_null().sum() > 0
    on_disk = pl.read_parquet(tmp_path / "wbb" / "pbp" / "parquet" / f"ncaa_wbb_pbp_{2025}.parquet")
    assert set(_PBP_CANON) <= set(on_disk.columns)


def test_possessions_carry_the_canonical_columns(id_root: Path, tmp_path: Path):
    pbp = build_season("pbp", 2025, base=tmp_path, raw_root=id_root)
    out = build_season("possessions", 2025, base=tmp_path, raw_root=id_root, pbp=pbp)
    release = _release_possessions(id_root)

    assert out.height == release.height
    assert set(_POSS_CANON) <= set(out.columns)
    assert out.schema["home_team_id"] == pl.Int64 and out.schema["is_home_offense"] == pl.Boolean
    assert out["is_home_offense"].null_count() == 0
    assert out["start_score_off"].null_count() == 0
    assert out["points"].sum() > 0
    # the released columns keep their values and dtypes
    for col in release.columns:
        assert out.schema[col] == release.schema[col], col
    assert out.select(release.columns).equals(release.sort("contest_id", maintain_order=True))
    assert all(c in out.columns for c in _KEPT)


def test_possessions_alone_read_the_written_pbp(id_root: Path, tmp_path: Path, monkeypatch):
    """One dataset per process (run_historical_publish.sh): the possessions read the pbp parquet, not the raw."""
    pbp = build_season("pbp", 2025, base=tmp_path, raw_root=id_root)
    joined = build_season("possessions", 2025, base=tmp_path, raw_root=id_root, pbp=pbp)

    from ncaa_wbb_data_build import build as build_mod

    real = build_mod._build_direct

    def no_pbp_extract(dataset, family, *a, **k):
        assert family != "pbp", "the possessions re-extracted the pbp instead of reading the parquet"
        return real(dataset, family, *a, **k)

    monkeypatch.setattr(build_mod, "_build_direct", no_pbp_extract)
    alone = build_season("possessions", 2025, base=tmp_path, raw_root=id_root)
    assert alone.equals(joined)


def test_possessions_alone_without_a_pbp_parquet_extract_it(id_root: Path, tmp_path: Path):
    joined = build_season(
        "possessions",
        2025,
        base=tmp_path / "a",
        raw_root=id_root,
        pbp=build_season("pbp", 2025, base=tmp_path / "a", raw_root=id_root),
    )
    alone = build_season("possessions", 2025, base=tmp_path / "b", raw_root=id_root)
    assert alone.equals(joined)


def test_possessions_of_an_empty_season_build_nothing(tmp_path: Path):
    out = build_season("possessions", 1999, base=tmp_path, raw_root=RAW_ROOT)
    assert out.height == 0
    assert not (tmp_path / "wbb" / "possessions").exists()


def test_a_parse_without_the_id_inputs_gets_null_ids(tmp_path: Path):
    """The committed fixture's parse predates the ids: the columns still land, typed and null, and nothing fails."""
    pbp = build_season("pbp", 2025, base=tmp_path, raw_root=RAW_ROOT)
    poss = build_season("possessions", 2025, base=tmp_path, raw_root=RAW_ROOT, pbp=pbp)
    for col, dtype in _PBP_CANON.items():
        assert pbp.schema[col] == dtype, col
    assert pbp["home_team_id"].null_count() == pbp.height
    assert pbp["order_index"].null_count() == 0  # what needs no id is still filled
    assert "home_espn_team_id" not in pbp.columns  # the stand-ins are not published
    assert poss.schema["home_team_id"] == pl.Int64 and poss["home_team_id"].null_count() == poss.height
    assert "home_1_player_id" not in poss.columns
