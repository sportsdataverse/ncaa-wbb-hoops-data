"""The box-score prior for the league-wide RAPM, and how uncertain it is.

``build_rapm_league.py`` shrinks each player toward what his
box score predicts instead of toward zero. Three steps, all pure functions of
frames the build already read:

* :func:`box_features` -- a season's box rows to per-100-possession rates;
* :func:`fit_spm` / :func:`spm_prior` -- a ridge of earlier seasons' one-season
  RAPM on those rates, applied to this season's rates;
* :func:`prior_error` -- each prior's own standard error, by deleting one game at a
  time, for ``solve_rapm_league(prior_variance=True)``.

Moved from ``experiments/rapm_stabilization.py`` (2026-09-02 comparison, settings
frozen on 2014-2015) and sportsdataverse-py ``tools/models/cbb_rapm_prior_se``
(the error term and the test it passed on 2026-12-26). Nothing here is tuned.
"""

from __future__ import annotations

import math

import numpy as np
import polars as pl

#: Box counts, all present in the published ``player_box`` of every season.
BOX_COUNTS = [
    "pts", "orb", "drb", "ast", "stl", "blk", "tov", "pf",
    "fga", "fgm", "tpa", "tpm", "fta", "ftm",
    "rima", "rimm", "mida", "midm", "pbacka", "pbackm",
    "blk_rim", "blk_mid", "blk_three", "fgm_ast",
]  # fmt: skip
SPM_FEATURES = [f"{c}_p100" for c in BOX_COUNTS] + [
    "ts_pct",
    "efg_pct",
    "tp_rate",
    "ft_rate",
    "mins_per_poss",
]
SPM_TARGET_SEASONS = 3  # the box model learns from RAPM of seasons t-3 .. t-1
SPM_MIN_POSS = 400  # target-noise floor on its training rows
#: Prior scaled by ``poss / (poss + k)``; frozen per league on 2014-2015.
SHRINK_K = {"mbb": 100.0, "wbb": 0.0}
#: Below this many games a player's own jackknife is unusable; the league's
#: possession-weighted variance stands in.
MIN_JACKKNIFE_GAMES = 3


class NoPriorError(ValueError):
    """No player has enough games yet to measure the prior's own error."""


def person_box(player_box: pl.DataFrame, season_key: pl.DataFrame) -> pl.DataFrame:
    """One season's box rows keyed by ``person_id`` (``season_key``: player_id -> person_id)."""
    assert player_box.schema["player_id"] == season_key.schema["player_id"], (
        "player_id dtype mismatch"
    )
    return player_box.select(
        pl.col("contest_id").cast(pl.Int64, strict=False),
        "player_id",
        "mins",
        "o_poss",
        *BOX_COUNTS,
    ).join(season_key.select("player_id", "person_id"), on="player_id", how="inner")


def _rates(tot: np.ndarray, poss: np.ndarray, mins: np.ndarray) -> np.ndarray:
    """:data:`SPM_FEATURES` from box totals; a ratio with no attempts under it is 0."""
    c = {k: tot[:, i] for i, k in enumerate(BOX_COUNTS)}
    with np.errstate(divide="ignore", invalid="ignore"):
        x = np.column_stack(
            [100.0 * c[k] / poss for k in BOX_COUNTS]
            + [
                c["pts"] / (2.0 * (c["fga"] + 0.44 * c["fta"])),
                (c["fgm"] + 0.5 * c["tpm"]) / c["fga"],
                c["tpa"] / c["fga"],
                c["fta"] / c["fga"],
                mins / poss,
            ]
        )
    return np.where(np.isfinite(x), x, 0.0)


def box_features(box: pl.DataFrame) -> pl.DataFrame:
    """Per-``person_id`` rates over the games in ``box`` (from :func:`person_box`).

    Pass only the games the fit uses: a held-out game must not reach the prior.
    """
    tot = (
        box.group_by("person_id")
        .agg(pl.col("o_poss", "mins", *BOX_COUNTS).sum())
        .filter(pl.col("o_poss") > 0)
        .sort("person_id")
    )
    x = _rates(
        tot.select(BOX_COUNTS).to_numpy().astype(np.float64),
        tot["o_poss"].to_numpy().astype(np.float64),
        tot["mins"].to_numpy().astype(np.float64),
    )
    return tot.select("person_id", "o_poss").with_columns(
        pl.Series(f, x[:, i]) for i, f in enumerate(SPM_FEATURES)
    )


def _ridge(
    z: np.ndarray, y: np.ndarray, w: np.ndarray, alpha: float
) -> "tuple[np.ndarray, float]":
    """Weighted ridge on features standardised over all rows; ``y`` centred on its mean.

    On a subset of the rows (:func:`_pick_alpha`'s folds) ``z`` is only nearly
    centred, so the intercept is not quite the unpenalised one. That is the
    method as tested; ``models/REGISTRY.md`` has what it changes.
    """
    y0 = float(np.average(y, weights=w))
    zw = z * w[:, None]
    g = z.T @ zw + alpha * np.eye(z.shape[1])
    return np.linalg.solve(g, zw.T @ (y - y0)), y0


def _pick_alpha(
    z: np.ndarray, y: np.ndarray, w: np.ndarray, seasons: np.ndarray
) -> float:
    """Leave-one-SEASON-out weighted MSE; a random split would leak people."""
    grid = np.logspace(-2, 5, 29)
    uniq = sorted(set(seasons.tolist()))
    if len(uniq) < 2:
        return float(grid[len(grid) // 2])
    best, best_mse = grid[0], math.inf
    for a in grid:
        num = den = 0.0
        for s in uniq:
            te = seasons == s
            coef, y0 = _ridge(z[~te], y[~te], w[~te], float(a))
            err = y[te] - (z[te] @ coef + y0)
            num += float(np.sum(w[te] * err**2))
            den += float(np.sum(w[te]))
        if num / den < best_mse:
            best, best_mse = float(a), num / den
    return float(best)


def fit_spm(past: "dict[int, tuple[pl.DataFrame, pl.DataFrame]]") -> dict:
    """The box model from earlier seasons: ``{season: (box_features, one-season RAPM)}``."""
    rows = []
    for s, (feats, rapm) in sorted(past.items()):
        target = rapm.select(
            pl.col("player_id").alias("person_id"),
            "orapm",
            "drapm",
            (pl.col("off_poss") + pl.col("def_poss")).alias("poss"),
        )
        rows.append(
            feats.join(target, on="person_id", how="inner")
            .filter(pl.col("poss") >= SPM_MIN_POSS)
            .with_columns(pl.lit(s).alias("_season"))
        )
    if not rows:
        raise RuntimeError("fit_spm: no earlier season to learn from")
    train = pl.concat(rows, how="vertical").sort("_season", "person_id")
    x = train.select(SPM_FEATURES).to_numpy().astype(np.float64)
    w = train["poss"].to_numpy().astype(np.float64)
    mean = np.average(x, axis=0, weights=w)
    sd = np.sqrt(np.average((x - mean) ** 2, axis=0, weights=w))
    sd[sd == 0] = 1.0
    z = (x - mean) / sd
    models = {}
    for side in ("orapm", "drapm"):
        y = train[side].to_numpy().astype(np.float64)
        alpha = _pick_alpha(z, y, w, train["_season"].to_numpy())
        models[side] = (*_ridge(z, y, w, alpha), alpha)
    return {
        "models": models,
        "mean": mean,
        "sd": sd,
        "n_train": train.height,
        "alphas": {k: v[2] for k, v in models.items()},
        "seasons": sorted(past),
    }


def _predict(spm: dict, x: np.ndarray) -> np.ndarray:
    """``(n, 2)`` offense and defense predictions."""
    z = (x - spm["mean"]) / spm["sd"]
    return np.column_stack(
        [z @ spm["models"][s][0] + spm["models"][s][1] for s in ("orapm", "drapm")]
    )


def spm_prior(
    spm: dict, feats: pl.DataFrame, exposure: pl.DataFrame, shrink_k: float = 0.0
) -> pl.DataFrame:
    """``prior_mean`` for ``solve_rapm_league``: ``player_id``, ``orapm_prior``, ``drapm_prior``.

    ``exposure`` holds the season's possessions of the players the fit rates
    (``player_id``, ``poss``). Each prediction is scaled by ``poss / (poss + shrink_k)``,
    then the league is re-centred to a possession-weighted mean of zero, because the
    RAPM scale is centred by construction.
    """
    pred = _predict(spm, feats.select(SPM_FEATURES).to_numpy().astype(np.float64))
    keep = pl.col("poss") / (pl.col("poss") + shrink_k)
    out = (
        feats.select(
            pl.col("person_id").alias("player_id"),
            pl.Series("orapm_prior", pred[:, 0]),
            pl.Series("drapm_prior", pred[:, 1]),
        )
        .join(exposure, on="player_id", how="inner")
        .with_columns(
            (pl.col(c) * keep).alias(c) for c in ("orapm_prior", "drapm_prior")
        )
        .sort("player_id")
    )
    w = out["poss"].to_numpy().astype(np.float64)
    return out.select(
        "player_id",
        *[
            (pl.col(c) - float(np.average(out[c].to_numpy(), weights=w))).alias(c)
            for c in ("orapm_prior", "drapm_prior")
        ],
    )


def prior_error(
    spm: dict, box: pl.DataFrame, exposure: pl.DataFrame, shrink_k: float = 0.0
) -> pl.DataFrame:
    """Delete-one-game jackknife of each prior: ``orapm_prior_se``, ``drapm_prior_se``, ``prior_od_cov``.

    Same ``box`` as :func:`box_features`. The box model's coefficients are held
    fixed, so their own error (shared by every player) is not in it. Nor is a
    player's own pull on the league mean that :func:`spm_prior` subtracts: leaving
    it out overstates his error by his share of possessions, under 0.1%.

    Raises:
        ValueError: nobody has :data:`MIN_JACKKNIFE_GAMES` games, so there is no
            error to measure or to lend.
    """
    g = (
        box.group_by("person_id", "contest_id")
        .agg(pl.col("o_poss", "mins", *BOX_COUNTS).sum())
        .filter(pl.col("o_poss") > 0)
        .sort("person_id", "contest_id")
    )
    cols = ["o_poss", "mins", *BOX_COUNTS]
    one = g.select(cols).to_numpy().astype(np.float64)
    total = g.select(pl.col(cols).sum().over("person_id")).to_numpy().astype(np.float64)
    left = total - one
    pred = _predict(spm, _rates(left[:, 2:], left[:, 0], left[:, 1]))
    n = pl.len().over("person_id")
    dev = (
        g.select("person_id")
        .with_columns(pl.Series("o", pred[:, 0]), pl.Series("d", pred[:, 1]))
        .with_columns(n.alias("n"))
        .filter(pl.col("n") >= MIN_JACKKNIFE_GAMES)
        .with_columns(
            (pl.col(c) - pl.col(c).mean().over("person_id")).alias(c)
            for c in ("o", "d")
        )
    )
    f = (pl.col("n").first() - 1) / pl.col("n").first()
    var = dev.group_by("person_id").agg(
        (f * (pl.col("o") ** 2).sum()).alias("vo"),
        (f * (pl.col("d") ** 2).sum()).alias("vd"),
        (f * (pl.col("o") * pl.col("d")).sum()).alias("c"),
    )
    p = (
        g.group_by("person_id")
        .agg(pl.col("o_poss").sum())
        .join(var, on="person_id", how="left")
        .sort("person_id")
    )
    have = p.drop_nulls()
    if have.is_empty():
        raise NoPriorError(
            f"no player has {MIN_JACKKNIFE_GAMES} games with a possession: "
            "there is no prior error to measure or to borrow"
        )
    w = have["o_poss"].cast(pl.Float64)
    league = {k: float((have[k] * w * w).sum() / w.sum()) for k in ("vo", "vd", "c")}
    s = pl.col("poss") / (pl.col("poss") + shrink_k)
    return (
        p.with_columns(
            pl.col(k).fill_null(v / pl.col("o_poss")) for k, v in league.items()
        )
        .rename({"person_id": "player_id"})
        .join(exposure, on="player_id", how="inner")
        .select(
            "player_id",
            (s * pl.col("vo").sqrt()).alias("orapm_prior_se"),
            (s * pl.col("vd").sqrt()).alias("drapm_prior_se"),
            (s * s * pl.col("c")).alias("prior_od_cov"),
        )
        .sort("player_id")
    )
