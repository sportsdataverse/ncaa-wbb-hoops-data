"""Direct family extractor -- NCAA's parsed families are already tidy.

Unlike WNBA (which reshapes raw ESPN JSON through per-family helpers), the
NCAA parser already emits tidy per-family row lists. The only job here is to
build a frame from those rows and pin ``contest_id``/``season`` onto it.
"""

from __future__ import annotations

import re
from typing import Any

import polars as pl
from sportsdataverse.mbb.mbb_ncaa_descriptors import add_ncaa_pbp_columns

from ncaa_wbb_data_build.score_order import orient_possessions, orient_scores


def _dig(d: Any, *keys: str) -> Any:
    """None-safe nested dict lookup: ``_dig(r, "a", "b")`` == ``r["a"]["b"]`` or None."""
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _player_names(entries: Any) -> "list[str]":
    if not isinstance(entries, list):
        return []
    return [n for n in (_dig(p, "id", "name") for p in entries) if n]


def _flatten_lineup_row(r: dict) -> "dict[str, Any]":
    """One nested engine lineup-stint row -> flat scalars.

    The engine emits deep structs (score_info, team/opponent, players lists,
    team_stats/opponent_stats shot-family trees) whose exact shape varies
    game-to-game -- flattening the DICT here is robust to absent branches
    (``.get`` chains) where polars ``struct.field`` on a Null-typed field
    errors, and it removes the cross-game struct-schema concat hazard.
    Stats flatten at the TOTALS level per side (``""``/``opp_`` prefixes).
    """
    from ncaa_wbb_data_build.derived import lineup_key

    # ponytail: totals only -- the early/orb sub-splits stay in the raw JSON;
    # add columns here if a consumer ever needs them.
    # Sorted so player_1..5 are positionally consistent across every stint of
    # the same unit ("Last, First" names -> last-name order).
    players = sorted(_player_names(r.get("players")))
    team_name = _dig(r, "team", "team", "name")
    out: "dict[str, Any]" = {
        "lineup_key": lineup_key(team_name, players),
        "date": r.get("date"),
        "location_type": r.get("location_type"),
        "team": _dig(r, "team", "team", "name"),
        "team_year": _dig(r, "team", "year", "value"),
        "opponent": _dig(r, "opponent", "team", "name"),
        "lineup_id": _dig(r, "lineup_id", "value"),
        "start_min": r.get("start_min"),
        "end_min": r.get("end_min"),
        "duration_mins": r.get("duration_mins"),
        **{
            f"player_{i + 1}": (players[i] if i < len(players) else None)
            for i in range(5)
        },
        "players_in": " | ".join(_player_names(r.get("players_in"))) or None,
        "players_out": " | ".join(_player_names(r.get("players_out"))) or None,
        "start_scored": _dig(r, "score_info", "start", "scored"),
        "start_allowed": _dig(r, "score_info", "start", "allowed"),
        "end_scored": _dig(r, "score_info", "end", "scored"),
        "end_allowed": _dig(r, "score_info", "end", "allowed"),
        "start_diff": _dig(r, "score_info", "start_diff"),
        "end_diff": _dig(r, "score_info", "end_diff"),
        "player_count_error": r.get("player_count_error"),
    }
    for prefix, side in (("", "team_stats"), ("opp_", "opponent_stats")):
        s = r.get(side) or {}
        g = lambda *ks: _dig(s, *ks)  # noqa: E731 - tiny local accessor
        out.update(
            {
                f"{prefix}poss": g("num_possessions"),
                f"{prefix}pts": g("pts"),
                f"{prefix}plus_minus": g("plus_minus"),
                f"{prefix}fga": g("fg", "attempts", "total"),
                f"{prefix}fgm": g("fg", "made", "total"),
                f"{prefix}rima": g("fg_rim", "attempts", "total"),
                f"{prefix}rimm": g("fg_rim", "made", "total"),
                f"{prefix}rim_ast": g("fg_rim", "ast", "total"),
                f"{prefix}mida": g("fg_mid", "attempts", "total"),
                f"{prefix}midm": g("fg_mid", "made", "total"),
                f"{prefix}mid_ast": g("fg_mid", "ast", "total"),
                f"{prefix}fg2a": g("fg_2p", "attempts", "total"),
                f"{prefix}fg2m": g("fg_2p", "made", "total"),
                f"{prefix}tpa": g("fg_3p", "attempts", "total"),
                f"{prefix}tpm": g("fg_3p", "made", "total"),
                f"{prefix}tp_ast": g("fg_3p", "ast", "total"),
                f"{prefix}fta": g("ft", "attempts", "total"),
                f"{prefix}ftm": g("ft", "made", "total"),
                f"{prefix}orb": g("orb", "total"),
                f"{prefix}drb": g("drb", "total"),
                f"{prefix}to": g("to", "total"),
                f"{prefix}stl": g("stl", "total"),
                f"{prefix}blk": g("blk", "total"),
                f"{prefix}ast": g("assist", "total"),
                f"{prefix}foul": g("foul", "total"),
            }
        )
    return out


def _augment_pbp(frame: pl.DataFrame, contest_id: str) -> pl.DataFrame:
    """sdv-py's NCAA play columns on one game's parsed rows (``add_ncaa_pbp_columns``).

    The vendor qualifiers (``points_in_paint``, ``from_turnover``, ``second_chance``, ``fast_break``,
    ``foul_subtype``, ...), the shared descriptors (``ft_number`` / ``ft_attempts``, ``foul_class``,
    ``is_shooting_foul``, ``is_one_and_one``, ``foul_tech_class``, ``turnover_type_std``, ``is_assisted``,
    ``timeout_type``, ``challenge_outcome``, ...) and the possession context, the same columns sdv-py's
    ``parse_ncaa_bb_game_pbp`` gives. Rows parsed before sdv-py added the qualifiers get them from
    ``event_description`` first. The columns this module used to parse itself are covered under sdv-py's
    names: ``is_paint`` is ``points_in_paint``, ``is_fastbreak`` ``fast_break``, ``is_second_chance``
    ``second_chance``, ``is_from_turnover`` ``from_turnover``, ``ft_awarded`` ``free_throws_awarded``,
    ``assist_player`` ``player_2`` with ``is_assisted``, ``turnover_type`` ``turnover_subtype``.
    """
    if frame.is_empty():
        return frame
    # the builder keys its windows on game_id; parsed JSON before sdv-py #1534 carries contest_id only
    stand_in = "game_id" not in frame.columns
    if stand_in:
        frame = frame.with_columns(pl.lit(contest_id, dtype=pl.Utf8).alias("game_id"))
    out = add_ncaa_pbp_columns(frame)
    return out.drop("game_id") if stand_in else out


_OVERTIME = re.compile(r"\d+(?:st|nd|rd|th)\s*OT", re.I)


def _overtime_as_period(rows: "list[dict]") -> "list[dict]":
    """Put a stat's overtime rows back under the stat.

    Until the fix in sportsdataverse-py the parser read the page's overtime label as a
    stat of its own: ``stat="1stOT", period="total"`` right after the rows of the stat
    it splits. Rows the fixed parser wrote pass through unchanged.
    """
    out, stat = [], None
    for row in rows:
        if _OVERTIME.fullmatch(row.get("stat") or ""):
            row = {**row, "stat": stat, "period": row["stat"]}
        else:
            stat = row.get("stat")
        out.append(row)
    return out


def extract_family(
    final: dict, family: str, *, season: int, contest_id: str
) -> pl.DataFrame:
    """Build the family's frame from one game's parsed JSON, tagged with contest_id/season.

    ``contest_id`` always overwrites any value already present in the rows,
    pinning it to Utf8 (dtype discipline: contest_id is Utf8 everywhere).
    An empty family still returns the two literal columns so
    ``pl.concat(..., how="diagonal_relaxed")`` across games works even when
    some games have an empty family.
    """
    rows = final.get(family) or []
    if family == "lineups":
        rows = [_flatten_lineup_row(r) for r in rows]
    elif family == "pbp":
        rows = orient_scores(rows)
    elif family == "possessions":
        rows = orient_possessions(rows, final.get("pbp") or [])
    elif family == "team_stats":
        rows = _overtime_as_period(rows)
    if not rows:
        # pl.DataFrame([]) is 0x0 -- with_columns would broadcast the
        # literals to 1 row instead of 0. Build the empty frame with an
        # explicit 0-row schema so it stays concat-safe.
        return pl.DataFrame(schema={"contest_id": pl.Utf8, "season": pl.Int64})
    frame = pl.DataFrame(rows, infer_schema_length=None)
    if family == "pbp":
        frame = _augment_pbp(frame, contest_id)
    elif family == "officials":
        # Null in every game that names no crew roles: without the cast the
        # column's type would depend on which games a season holds.
        frame = frame.with_columns(pl.col("role").cast(pl.Utf8))
    elif family == "lineups" and "start_min" in frame.columns:
        frame = frame.with_columns(
            pl.col("start_min")
            .rank("ordinal")
            .over("team")
            .cast(pl.Int64)
            .alias("stint_num")
        )
    return frame.with_columns(
        pl.lit(contest_id, dtype=pl.Utf8).alias("contest_id"),
        pl.lit(season, dtype=pl.Int64).alias("season"),
    )
