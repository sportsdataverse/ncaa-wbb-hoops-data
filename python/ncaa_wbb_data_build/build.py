"""Per-season build driver -- ties ingest -> reshapers/derived -> concat -> io together.

Two paths, keyed off ``config.REGISTRY[dataset].family``:

- DIRECT (6 datasets): read each game's parsed JSON, extract the family,
  concat across the season. One bad game is logged + skipped (R tryCatch
  parity); past ``NCAA_BUILD_MAX_FAILED_FRACTION`` of the season's games the
  season raises ``SeasonFailedError`` before anything is written.
- DERIVED (schedule, rosters, team_ids): built from all season finals (or,
  for team_ids, from no finals at all) by ``derived.py``.

Either way the result is written via ``io.write_dataset`` and, if requested,
published lazily (see the local ``publish`` import below -- deferred so that
importing ``publish`` -- which shells out to ``gh`` -- isn't a hard
requirement just to ``import ncaa_wbb_data_build.build``).
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import polars as pl
from tqdm import tqdm

from ncaa_wbb_data_build import derived, ingest, io, reshapers
from ncaa_wbb_data_build._logging import get_logger
from ncaa_wbb_data_build.config import REGISTRY

log = get_logger()

# Non-TTY runs (CI) get a heartbeat line every N games instead of a tqdm bar.
_PROGRESS_EVERY = 250


def build_season(
    dataset: str,
    season: int,
    *,
    base: str | Path,
    raw_root: str | Path | None = None,
    publish_release: bool = False,
    dry_run: bool = False,
    pbp: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Build one dataset/season from the raw checkout: reshape/derive, write, (opt) publish.

    Args:
        dataset: Key into ``config.REGISTRY`` (e.g. ``"pbp"``, ``"schedule"``).
        season: Season ending year (e.g. 2025 for 2024-25).
        base: Output root directory for ``io.write_dataset``.
        raw_root: Sibling ``ncaa-wbb-hoops-raw`` checkout root (arg > env).
        publish_release: If True, upload the written files via ``publish.publish_dataset``.
        dry_run: If True, run the publish step in dry-run mode (no ``gh`` calls).
        pbp: The same season's built ``pbp`` frame, for ``possessions``: its canonical columns read the
            play-by-play. Without it the season's pbp parquet under *base* is read, or, when absent, the
            season's pbp is extracted here again (about 1.4 s a game).

    Returns:
        pl.DataFrame: The built season frame, or an empty frame if nothing qualified.
    """
    spec = REGISTRY[dataset]
    root = ingest.raw_root(raw_root)
    started = time.monotonic()

    if spec.family is not None:
        out = _build_direct(dataset, spec.family, season, root)
        if dataset == "pbp":
            out = with_canonical_pbp_columns(out)
        elif dataset == "possessions" and out.height:
            if pbp is None:  # built alone (one dataset per process): the season's pbp
                pbp = _season_pbp(season, root, base, out)
            out = with_canonical_possession_columns(out, pbp)
    elif dataset == "team_ids":
        out = derived.team_ids(season)
    elif dataset == "team_rosters":
        out = derived.team_rosters(season, root)
    elif dataset in ("schedule", "rosters", "matchup_stints"):
        contest_ids = ingest.season_contest_ids(season, raw_root=root)
        if not contest_ids:
            log.warning(
                "%s %s: no contest_ids in schedule_master; nothing built",
                dataset,
                season,
            )
            return pl.DataFrame()
        finals = [
            f
            for cid in contest_ids
            if (f := ingest.read_parsed(cid, raw_root=root)) is not None
        ]
        builder = {
            "schedule": derived.schedule,
            "rosters": derived.rosters,
            "matchup_stints": derived.matchup_stints,
        }[dataset]
        out = builder(finals, season)
    else:
        raise ValueError(
            f"{dataset}: no DIRECT family and no DERIVED builder registered"
        )

    if out.height == 0:
        # _build_direct already warns (empty contest_ids or 0 games extracted)
        # before returning an empty frame -- don't warn twice for that path.
        if spec.family is None:
            log.warning("%s %s: 0 rows built; nothing written", dataset, season)
        return out

    io.write_dataset(out, spec, season, base=base, release=publish_release or dry_run)
    if publish_release or dry_run:
        from ncaa_wbb_data_build import (
            publish,
        )  # lazy: avoid a hard `gh` dependency for plain imports

        publish.publish_dataset(spec, season, base=base, dry_run=dry_run)

    log.info(
        "%s %s: done -- %d rows in %.1fs",
        dataset,
        season,
        out.height,
        time.monotonic() - started,
    )
    return out


#: Published possessions columns ``ncaa_possessions_canonical`` would retype (Int64 0/1, ``is_assisted`` a 0-2 count,
#: to Boolean): kept as released, so no consumer's dtype changes. The owner decides whether they flip (NM-0064).
_KEEP_RELEASE_COLUMNS = ("is_assisted", "is_transition", "is_garbage_time")


#: Inputs of ``ncaa_*_canonical`` that a parse predating the ESPN ids / on-floor player ids lacks (the hermetic
#: fixture's): stood in as typed nulls, so their canonical id columns are null rather than the season failing.
_ID_INPUTS = (
    "home_espn_team_id",
    "away_espn_team_id",
    *(f"{side}_{n}_player_id" for side in ("home", "away") for n in range(1, 6)),
)


def _id_stand_ins(frame: pl.DataFrame, label: str) -> tuple[pl.DataFrame, list[str]]:
    missing = [c for c in _ID_INPUTS if c not in frame.columns]
    if missing:
        log.warning("%s: the parsed rows have no %s; those canonical ids are null", label, ", ".join(missing))
        frame = frame.with_columns(pl.lit(None, dtype=pl.Utf8).alias(c) for c in missing)
    return frame, missing


def with_canonical_pbp_columns(pbp: pl.DataFrame) -> pl.DataFrame:
    """The NBA release's names on the season's pbp (sportsdataverse-py ``ncaa_pbp_canonical``, NM-0064).

    ``order_index``, ``possession_number``, ``seconds_remaining``, the team ids as Int64 ESPN ids
    (``home_team_id`` / ``away_team_id`` / ``offense_team_id`` / ``defense_team_id``), ``is_home_offense`` and the
    players by role (``off_player_n_id`` / ``def_player_n_id``). Run on the season, in the release's row order,
    not per game: it groups by ``contest_id`` (identical output) at about a twentieth of the per-game cost.
    """
    from sportsdataverse.mbb.mbb_ncaa_pbp_canonical import ncaa_pbp_canonical

    if pbp.is_empty():
        return pbp
    staged, stand_ins = _id_stand_ins(pbp, "pbp")
    return ncaa_pbp_canonical(staged.rechunk()).drop(stand_ins)


def with_canonical_possession_columns(
    poss: pl.DataFrame, pbp: pl.DataFrame
) -> pl.DataFrame:
    """The NBA possessions release's names (sportsdataverse-py ``ncaa_possessions_canonical``, NM-0064).

    ``game_id``, ``possession_number``, ``number_in_period``, the team ids, ``is_home_offense``, the players by
    role, the order range and clock, the start scores, the offense's box (``fg2a``..``tov``), ``points``,
    ``is_second_chance``, ``duration_seconds`` and ``seconds_to_first_shot``, read from *pbp*, the same season
    and build. ``is_assisted`` / ``is_transition`` / ``is_garbage_time`` keep their released dtypes.
    """
    from sportsdataverse.mbb.mbb_ncaa_pbp_canonical import ncaa_possessions_canonical

    if poss.schema["contest_id"] != pbp.schema["contest_id"]:
        raise ValueError(
            f"contest_id dtypes differ: possessions {poss.schema['contest_id']} vs pbp {pbp.schema['contest_id']}"
        )
    staged, stand_ins = _id_stand_ins(poss, "possessions")
    pbp, _ = _id_stand_ins(pbp, "possessions' pbp")
    # keeps the possessions' row order
    out = ncaa_possessions_canonical(staged.rechunk(), pbp.rechunk()).drop(stand_ins)
    return out.with_columns(poss[c] for c in _KEEP_RELEASE_COLUMNS if c in poss.columns)


def _season_pbp(
    season: int, root: Path, base: str | Path, poss: pl.DataFrame
) -> pl.DataFrame:
    """The season's pbp for the possessions' canonical columns: the parquet a pbp build wrote under *base*, when
    it covers every possessions contest, else extracted from the raw store again."""
    spec = REGISTRY["pbp"]
    path = (
        Path(base)
        / io._LEAGUE
        / spec.dataset
        / "parquet"
        / f"{spec.stem}_{season}.parquet"
    )
    if path.exists():
        pbp = pl.read_parquet(path)
        if (
            "contest_id" in pbp.columns
            and pbp.schema["contest_id"] == poss.schema["contest_id"]
        ):
            uncovered = (
                poss.select("contest_id")
                .unique()
                .join(pbp.select("contest_id").unique(), on="contest_id", how="anti")
            )
            if uncovered.is_empty():
                log.info(
                    "possessions %s: canonical columns read the pbp at %s", season, path
                )
                return pbp
        log.warning(
            "possessions %s: %s does not cover these possessions; extracting the pbp again",
            season,
            path,
        )
    return _build_direct("pbp", "pbp", season, root)


class SeasonFailedError(RuntimeError):
    """More of a season's games failed to extract than ``NCAA_BUILD_MAX_FAILED_FRACTION`` allows."""


def _max_failed_fraction() -> float:
    """The share of a season's games that may fail to extract (``NCAA_BUILD_MAX_FAILED_FRACTION``, 0.005)."""
    raw = os.environ.get("NCAA_BUILD_MAX_FAILED_FRACTION", "0.005")
    try:
        frac = float(raw)
    except ValueError:
        raise ValueError(f"NCAA_BUILD_MAX_FAILED_FRACTION must be a number in [0, 1], got {raw!r}") from None
    if not 0.0 <= frac <= 1.0:  # also refuses nan
        raise ValueError(f"NCAA_BUILD_MAX_FAILED_FRACTION must be a number in [0, 1], got {raw!r}")
    return frac


def _build_direct(
    dataset: str, family: str, season: int, root: str | Path
) -> pl.DataFrame:
    """DIRECT-path loop: per-game read + extract + concat; a bad game is skipped, too many raise."""
    max_failed = _max_failed_fraction()  # read before the loop: a bad value fails fast
    contest_ids = ingest.season_contest_ids(season, raw_root=root)
    if not contest_ids:
        log.warning(
            "%s %s: no contest_ids in schedule_master; nothing built", dataset, season
        )
        return pl.DataFrame()

    log.info(
        "%s %s: per-game build starting -- %d games", dataset, season, len(contest_ids)
    )
    frames: list[pl.DataFrame] = []
    missing = 0
    failed = 0
    for n, cid in enumerate(
        tqdm(contest_ids, desc=f"{dataset} {season}", disable=None), start=1
    ):
        final = ingest.read_parsed(cid, raw_root=root)
        if final is None:
            missing += 1
            continue
        try:
            frame = reshapers.extract_family(
                final, family, season=season, contest_id=cid
            )
        except Exception as e:  # one bad game must not abort the season
            log.warning(
                "%s %s: extract failed for game %s: %s", dataset, season, cid, e
            )
            failed += 1
            continue
        if frame.height:
            frames.append(frame)
        if not sys.stderr.isatty() and n % _PROGRESS_EVERY == 0:
            log.info(
                "%s %s: %d/%d games processed", dataset, season, n, len(contest_ids)
            )

    if missing:
        log.warning(
            "%s %s: %d/%d games had no readable payload",
            dataset,
            season,
            missing,
            len(contest_ids),
        )
    if failed:
        log.warning(
            "%s %s: %d/%d games failed to extract",
            dataset,
            season,
            failed,
            len(contest_ids),
        )
    # a few broken games are skipped; more is a systematic failure (an sdv-py change the pbp columns cannot
    # take), and publishing the rest would ship a season with a hole in it
    limit = max(1, int(len(contest_ids) * max_failed))
    if failed > limit:
        raise SeasonFailedError(
            f"{dataset} {season}: {failed}/{len(contest_ids)} games failed to extract, over the "
            f"{limit}-game limit (NCAA_BUILD_MAX_FAILED_FRACTION); nothing written"
        )
    if not frames:
        log.warning("%s %s: 0 games extracted; nothing written", dataset, season)
        return pl.DataFrame()

    out = pl.concat(frames, how="diagonal_relaxed")
    if "contest_id" in out.columns:
        out = out.sort("contest_id", maintain_order=True)
    return out
