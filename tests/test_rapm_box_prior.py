"""The box prior of ``ops/rapm_box_prior.py`` and the guards around the estimator it feeds.

Rates, priors and their jackknife errors are checked on one team's real season against a
plain recomputation. The build itself is gated by its own split-half checks; what is
tested here is that a season can only be published under the estimator named for it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops"))

import build_rapm_league as build  # noqa: E402
import publish_rapm_league as publish  # noqa: E402
import rapm_box_prior as rbp  # noqa: E402

LEAGUE = (
    "mbb" if (ROOT / "ops" / "oracle" / "ncaa_mbb_torvik.parquet").is_file() else "wbb"
)


@pytest.fixture(scope="module")
def box() -> pl.DataFrame:
    path = ROOT / "tests" / "fixtures" / "rapm_box_prior" / "player_box.parquet"
    raw = pl.read_parquet(path)
    ids = raw.select("player_id").unique()
    return rbp.person_box(
        raw, ids.with_columns(("p" + pl.col("player_id")).alias("person_id"))
    )


@pytest.fixture(scope="module")
def spm(box) -> dict:
    """A box model whose weights are known: offense follows points, defense follows steals."""
    x = rbp.box_features(box).select(rbp.SPM_FEATURES).to_numpy()
    n = len(rbp.SPM_FEATURES)
    o, d = np.zeros(n), np.zeros(n)
    o[rbp.SPM_FEATURES.index("pts_p100")], d[rbp.SPM_FEATURES.index("stl_p100")] = (
        2.0,
        1.0,
    )
    sd = x.std(axis=0)
    sd[sd == 0] = 1.0
    return {
        "models": {"orapm": (o, 0.5, 1.0), "drapm": (d, 0.0, 1.0)},
        "mean": x.mean(axis=0),
        "sd": sd,
    }


def _exposure(box: pl.DataFrame) -> pl.DataFrame:
    return (
        box.group_by("person_id")
        .agg((2.0 * pl.col("o_poss").sum()).alias("poss"))
        .rename({"person_id": "player_id"})
    )


def test_rates_are_season_totals_over_possessions(box):
    feats = rbp.box_features(box)
    assert feats.height == box.filter(pl.col("o_poss") > 0)["person_id"].n_unique()
    top = feats.sort("o_poss", descending=True).row(0, named=True)
    rows = box.filter(pl.col("person_id") == top["person_id"])
    pts, fga, fta, poss = (rows[c].sum() for c in ("pts", "fga", "fta", "o_poss"))
    assert top["pts_p100"] == pytest.approx(100 * pts / poss)
    assert top["ts_pct"] == pytest.approx(pts / (2 * (fga + 0.44 * fta)))
    values = feats.select(rbp.SPM_FEATURES).to_numpy()
    assert np.isfinite(values).all(), "a player with no attempts must not carry a NaN"


def test_a_prior_is_shrunk_by_exposure_and_centred(box, spm):
    feats, exposure = rbp.box_features(box), _exposure(box)
    raw = rbp.spm_prior(spm, feats, exposure, 0.0).join(exposure, on="player_id")
    kept = rbp.spm_prior(spm, feats, exposure, 100.0).join(exposure, on="player_id")
    for df in (raw, kept):
        assert float((df["orapm_prior"] * df["poss"]).sum()) == pytest.approx(
            0, abs=1e-6
        )
    # Undo the centring by differencing two players: only the shrink is left.
    a, b = raw.sort("poss").row(0, named=True), raw.sort("poss").row(-1, named=True)
    pred = dict(
        zip(
            feats["person_id"],
            rbp._predict(spm, feats.select(rbp.SPM_FEATURES).to_numpy())[:, 0],
        )
    )
    ka, kb = (r["poss"] / (r["poss"] + 100.0) for r in (a, b))
    k = dict(zip(kept["player_id"], kept["orapm_prior"]))
    ia, ib = a["player_id"], b["player_id"]
    assert k[ib] - k[ia] == pytest.approx(kb * pred[ib] - ka * pred[ia])
    assert b["orapm_prior"] - a["orapm_prior"] == pytest.approx(pred[ib] - pred[ia])


def test_prior_error_is_the_delete_one_game_jackknife(box, spm):
    exposure = _exposure(box)
    got = rbp.prior_error(spm, box, exposure, 100.0)
    assert got.height == rbp.box_features(box).height
    pid = exposure.sort("poss", descending=True)["player_id"][0]
    rows = box.filter((pl.col("person_id") == pid) & (pl.col("o_poss") > 0))
    games = rows["contest_id"].unique().to_list()
    preds = np.array(
        [
            rbp._predict(
                spm,
                rbp.box_features(rows.filter(pl.col("contest_id") != g))
                .select(rbp.SPM_FEATURES)
                .to_numpy(),
            )[0]
            for g in games
        ]
    )
    n, dev = len(games), preds - preds.mean(axis=0)
    poss = exposure.filter(pl.col("player_id") == pid)["poss"][0]
    keep = poss / (poss + 100.0)
    row = got.filter(pl.col("player_id") == pid).row(0, named=True)
    assert row["orapm_prior_se"] == pytest.approx(
        keep * np.sqrt((n - 1) / n * (dev[:, 0] ** 2).sum())
    )
    assert row["drapm_prior_se"] == pytest.approx(
        keep * np.sqrt((n - 1) / n * (dev[:, 1] ** 2).sum())
    )
    assert row["prior_od_cov"] == pytest.approx(
        keep**2 * (n - 1) / n * (dev[:, 0] * dev[:, 1]).sum()
    )


def test_a_player_with_too_few_games_borrows_the_league_error(box, spm):
    pid = (
        box.group_by("person_id")
        .agg(pl.col("o_poss").sum())
        .sort("o_poss")["person_id"][-1]
    )
    games = (
        box.filter((pl.col("person_id") == pid) & (pl.col("o_poss") > 0))["contest_id"]
        .unique()
        .sort()
    )
    short = box.filter(
        (pl.col("person_id") != pid) | pl.col("contest_id").is_in(games[:2].implode())
    )
    row = (
        rbp.prior_error(spm, short, _exposure(short))
        .filter(pl.col("player_id") == pid)
        .row(0, named=True)
    )
    full = (
        rbp.prior_error(spm, box, _exposure(box))
        .filter(pl.col("player_id") == pid)
        .row(0, named=True)
    )
    assert (
        np.isfinite(row["orapm_prior_se"])
        and row["orapm_prior_se"] > full["orapm_prior_se"]
    )


def test_no_prior_error_without_a_player_who_has_enough_games(box, spm):
    two = box["contest_id"].unique().sort()[: rbp.MIN_JACKKNIFE_GAMES - 1]
    short = box.filter(pl.col("contest_id").is_in(two.implode()))
    with pytest.raises(ValueError, match="no prior error"):
        rbp.prior_error(spm, short, _exposure(short))


def test_the_box_model_learns_only_from_the_seasons_it_is_given(box):
    feats = rbp.box_features(box)
    rapm = feats.select(
        pl.col("person_id").alias("player_id"),
        (0.3 * pl.col("pts_p100")).alias("orapm"),
        (0.3 * pl.col("stl_p100")).alias("drapm"),
        pl.lit(500).alias("off_poss"),
        pl.lit(500).alias("def_poss"),
    )
    fit = rbp.fit_spm({2011: (feats, rapm), 2012: (feats, rapm)})
    assert fit["seasons"] == [2011, 2012] and fit["n_train"] == 2 * feats.height
    pred = rbp._predict(fit, feats.select(rbp.SPM_FEATURES).to_numpy())[:, 0]
    assert np.corrcoef(pred, rapm["orapm"].to_numpy())[0, 1] > 0.99
    with pytest.raises(RuntimeError, match="no earlier season"):
        rbp.fit_spm({})


def _cached(usable: float) -> dict:
    return {"stints": pl.DataFrame(), "usable_fraction": usable, "n_games": 1}


def _window(league: str) -> dict:
    return {("season", league, s): _cached(0.9) for s in (2011, 2012)}


@pytest.mark.parametrize("league", ["mbb", "wbb"])
def test_a_full_window_is_built_with_the_box_prior(league):
    cache, bridge = _window(league), pl.DataFrame()
    got = build.choose_estimator(league, 2013, bridge, cache)
    assert got["estimator"] == build.BOX_PRIOR == "pooled_spm"
    assert sorted(got["pool"]) == [2011, 2012]
    before = build.choose_estimator(league, 2013, bridge, cache, prior=False)
    assert before["estimator"] == (
        "pooled" if league in build.POOLED_LEAGUES else "flat"
    )
    cache["season", league, 2011] = _cached(0.28)
    short = build.choose_estimator(league, 2013, bridge, cache)
    assert short == {"estimator": "flat", "pool": {}}


@pytest.mark.parametrize("league", ["mbb", "wbb"])
def test_a_listed_season_keeps_the_previous_method(league, monkeypatch):
    previous = "pooled" if league in build.POOLED_LEAGUES else "flat"
    monkeypatch.setitem(build.PREVIOUS_METHOD_SEASONS, league, {2013})
    got = build.choose_estimator(league, 2013, pl.DataFrame(), _window(league))
    assert got["estimator"] == build.published_estimator(league, 2013) == previous
    assert build.published_estimator(league, 2014) == build.BOX_PRIOR


@pytest.mark.parametrize("league", ["mbb", "wbb"])
def test_the_published_estimator_of_every_season(league):
    names = {s: build.published_estimator(league, s) for s in [*build.SEASONS, 2027]}
    kept = build.PREVIOUS_METHOD_SEASONS[league]
    assert [s for s, n in names.items() if n != build.BOX_PRIOR] == sorted(
        {2011, 2012} | kept
    )
    assert set(names.values()) <= set(build.ESTIMATORS)
    assert all((league, n) in build.SIGMA2_BAND for n in names.values())


@pytest.mark.parametrize(
    ("season", "right", "wrong"),
    [
        (2012, "flat", ("pooled", "pooled_spm", None)),
        # "flat" here is a season whose 3-season window was incomplete.
        (2024, "pooled_spm", ("flat", "pooled", "other", None)),
    ],
)
def test_the_publisher_takes_only_the_estimator_of_that_season(season, right, wrong):
    ok = {
        "gates_passed": True,
        "estimand": "league",
        "estimator": right,
        "external_gate": "passed",
        "torvik_spearman": 0.98,
        "torvik_teams": 350,
    }
    assert publish.check_league_gate_record(ok, LEAGUE, season) is None
    for bad in wrong:
        reason = publish.check_league_gate_record(
            {**ok, "estimator": bad}, LEAGUE, season
        )
        assert reason is not None and "estimator" in reason


def test_the_comparison_build_cannot_be_written_over_the_published_one(
    monkeypatch, capsys
):
    argv = ["x", "--league", LEAGUE, "--season", "2013", "--estimator", "no_prior"]
    monkeypatch.setattr(sys, "argv", [*argv, "--out", str(ROOT / "ops" / "out_league")])
    with pytest.raises(SystemExit):
        build.main()
    assert "--out must not be" in capsys.readouterr().err


def _files(monkeypatch, tmp_path, box: pl.DataFrame, games) -> None:
    """Point the build at a box score file holding ``games`` only."""
    path = tmp_path / "player_box.parquet"
    box.filter(pl.col("contest_id").is_in(list(games))).write_parquet(path)
    monkeypatch.setattr(build, "_data_file", lambda *a, **k: path)


def test_a_box_score_file_must_hold_the_seasons_games(monkeypatch, tmp_path, box):
    games = box.get_column("contest_id").unique(maintain_order=True)
    # the ids as `run_season` passes them for its own season: integers, not text
    season = pl.DataFrame({"contest_id": games.cast(pl.Int64)})
    _files(monkeypatch, tmp_path, box, games)
    assert build.box_games_missing(LEAGUE, 2024, season) is None
    _files(monkeypatch, tmp_path, box, games[: len(games) // 2])
    assert "of the games in possessions" in build.box_games_missing(
        LEAGUE, 2024, season
    )
    monkeypatch.setattr(build, "_data_file", lambda *a, **k: tmp_path / "none.parquet")
    assert "no player_box file" in build.box_games_missing(LEAGUE, 2024, season)


@pytest.mark.parametrize("fault", ["half the games", "too early in the season"])
def test_a_season_without_a_prior_is_held_not_crashed(
    monkeypatch, tmp_path, capsys, box, fault
):
    """The weekly job tells a held season from a broken one by the words GATE FAIL."""
    games = box.get_column("contest_id").unique(maintain_order=True)
    half = fault == "half the games"
    _files(monkeypatch, tmp_path, box, games[: len(games) // 2] if half else games)
    got = {
        "resolved": pl.DataFrame({"contest_id": games.cast(pl.Int64)}),
        "stints": pl.DataFrame({"n_poss": [1]}),
        "rosters": pl.DataFrame(),
        "usable_fraction": 0.9,
        "n_games": len(games),
    }

    def too_early(*args, **kwargs):
        raise rbp.NoPriorError("no player has 3 games")

    monkeypatch.setattr(build, "resolve_season", lambda *a, **k: got)
    monkeypatch.setattr(build, "_cached_season", lambda *a, **k: None)
    monkeypatch.setattr(
        build,
        "choose_estimator",
        lambda *a, **k: {"estimator": build.BOX_PRIOR, "pool": {}},
    )
    monkeypatch.setattr(build, "box_model", lambda *a, **k: {"seasons": [2023]})
    monkeypatch.setattr(build, "season_box", lambda *a, **k: box)
    monkeypatch.setattr(build, "box_prior", too_early)
    out = tmp_path / "out"
    ok, _ = build.run_season(LEAGUE, 2024, out, pl.DataFrame(), 0.0)
    said = capsys.readouterr().out
    assert not ok and "GATE FAIL" in said
    assert ("of the games" if half else "no player has 3 games") in said
    assert not list(out.iterdir())


def test_a_game_listed_twice_is_counted_once():
    """Rows of the published men's 2027 games; the first of each pair is the repeat."""
    day, nov10 = "11/28/2026", "11/10/2026"
    games = pl.DataFrame(
        {
            "contest_id": ["6638547", "6670672", "6634732", "6678092", "6661061"],
            "game_date": [nov10, nov10, day, day, "11/27/2026"],
            "home": ["Iowa", "Iowa"] + ["South Dakota St."] * 2 + ["South Alabama"],
            "away": ["Virginia Tech"] * 2 + ["South Alabama"] * 2 + ["Fresno St."],
        }
    )
    assert build.same_day_games(games) == [
        ["6634732", "6678092"],
        ["6638547", "6670672"],
    ]
    kept = build.drop_repeated_contests("mbb", games)
    assert kept["contest_id"].to_list() == ["6670672", "6678092"]
    assert build.same_day_games(kept) == []
    # the prepared frames hold the ids as integers
    ints = games.with_columns(pl.col("contest_id").cast(pl.Int64))
    assert build.drop_repeated_contests("mbb", ints).height == 2
    assert build.drop_repeated_contests("wbb", games).equals(games)
