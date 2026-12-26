"""Put each posted score on its own team before the play-by-play, schedule and possessions are built.

stats.ncaa.org writes a few pages' Score cell home-first where every other page writes it away-first, nearly
all of them neutral-site games. Raw games parsed before sportsdataverse-py #2089 carry those scores on the
wrong team. sportsdataverse-py fixes that when it reads the page; this is the same rule on the stored rows, so
the raw games don't have to be parsed again (a newer parser also counts possessions differently). On rows that
are already right it changes nothing, so it can stay after the raw games are parsed again.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sportsdataverse.mbb.mbb_ncaa_pbp_order import _posted_score, _rebuilt_score


def _swapped_groups(
    rows: list[dict[str, Any]], home: str, away: str
) -> dict[bool, bool]:
    """``{made: swapped}`` for the made shots (True) and the other rows (False), judged apart.

    A group is swapped when that brings it closer to the score the made shots add up to. A row votes only where
    the order within its second can't matter: a made shot alone in its second, or another row in a second
    without one.
    """
    clock = sorted(rows, key=lambda r: (r["period"], r["game_seconds"]))
    shots = Counter(
        (r["period"], r["game_seconds"]) for r in clock if r["event_result"] == "made"
    )
    gain = {True: 0, False: 0}
    for r, (h, a) in zip(clock, _rebuilt_score(clock, home, away), strict=True):
        made, hs, aw = r["event_result"] == "made", r["home_score"], r["away_score"]
        if hs is None or aw is None or shots[(r["period"], r["game_seconds"])] != made:
            continue
        gain[made] += abs(hs - h) + abs(aw - a) - abs(aw - h) - abs(hs - a)
    return {made: g > 0 for made, g in gain.items()}


def orient_scores(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One game's parsed play-by-play rows with every posted score on its own team.

    Also puts right what was read off the posted scores: the running score where it isn't the rebuilt one, and
    ``score_rebuilt_flag``. Returns ``rows`` itself when nothing is swapped, else new rows; ``rows`` is never
    changed, because the matchup stints are built from it too.
    """
    if not rows:
        return rows
    home, away = rows[0]["home"], rows[0]["away"]
    swapped = _swapped_groups(rows, home, away)
    if not any(swapped.values()):
        return rows
    out = [dict(r) for r in rows]
    for r in out:
        if (
            swapped[r["event_result"] == "made"]
            and r["home_score"] is not None
            and r["away_score"] is not None
        ):
            r["home_score"], r["away_score"] = r["away_score"], r["home_score"]
    if "score_source" in rows[0]:
        posted, rebuilt = (
            _posted_score(out, home, away),
            _rebuilt_score(out, home, away),
        )
        for r, po, rb in zip(out, posted, rebuilt, strict=True):
            if r["score_source"] != "rebuilt":
                r["home_running_score"], r["away_running_score"] = po
            if r["score_rebuilt_flag"] is not None:
                r["score_rebuilt_flag"] = po != rb
    return out


def orient_possessions(
    possessions: list[dict[str, Any]], rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """One game's possessions with the scores of :func:`orient_scores`.

    A possession's score is the one on its first play-by-play row. Returns ``possessions`` itself when nothing in
    ``rows``, the game's parsed play-by-play, is swapped.
    """
    out = orient_scores(rows)
    if out is rows:
        return possessions
    first: dict[Any, dict[str, Any]] = {}
    for r in out:
        first.setdefault(r["poss_num"], r)
    return [
        {**p, "home_score": r["home_score"], "away_score": r["away_score"]}
        for p in possessions
        for r in (first[p["poss_num"]],)
    ]
