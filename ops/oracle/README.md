# Torvik team-rating oracle (league-RAPM external gate)

`ncaa_wbb_torvik.parquet` — Bart Torvik women's T-Rank adjusted efficiencies,
**2021–2027 only** (2,438 team-seasons; Torvik's women's coverage starts
2021), crosswalked to stats.ncaa.org team names.

- Source: `https://barttorvik.com/ncaaw/<year>_team_results.csv` (the static
  CSV; `trank.php?csv=1` returns HTTP-200 HTML and must not be used).
- Captured 2026-08-18 by sdv-py `dev/ncaa_rapm/build_oracle.py` (greedy
  claim-consuming name matcher, ≈97% of D-I matched; unmatched tail is
  paren-disambiguated one-offs, deliberately not fuzzy-matched). Regenerate
  there and re-copy.
- 2027 (353 teams) added 2026-12-02 from Torvik's in-season CSV, about eight
  games in, by the same script (`--start 2021 --end 2027`). The rebuild
  re-derived every earlier season, and those rows are unchanged. A live
  season's rows go stale as it runs: refresh them before each live-season
  build.
- Columns: `season` (**Utf8**), `team` (stats.ncaa.org name — the join key),
  `torvik_team`, `adjoe`, `adjde`, `barthag`, `adjem` (= adjoe − adjde).
  No null or imputed-zero efficiency rows (verified 2026-08-24).

Consumed by `ops/build_rapm_league.py` gate 3: per-season
Spearman(team_net, adjem) ≥ 0.89 on ≥ 250 joined teams (floors frozen from
the observed 2026-08-24 sweep — min 0.9039 in the 2021 COVID season, all
other seasons ≥ 0.9723; never lowered). Seasons 2011–2020 publish via the
explicit `UNGATED_SEASONS` allowlist (no oracle exists), internal gates only.

The live season is refreshed weekly in season by `scripts/cron_weekly_rapm_league.sh`,
which runs `ops/refresh_torvik_oracle.py --league wbb --season <live>` (one static
CSV, the same crosswalk as the sdv-py builder) and commits the oracle when it moves,
so the oracle behind every live-season gate is in git.
