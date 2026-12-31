# Building and publishing

How the season tables and ratings are built, published and checked. To load the finished tables, see the
[README](../README.md).

## Input

The build reads [`ncaa-wbb-hoops-raw`](https://github.com/sportsdataverse/ncaa-wbb-hoops-raw):

- `wbb/json/{contest_id}.json.gz` (or plain `.json`): one parsed file per game.
- `wbb/wbb_schedule_master.parquet`, or the older name `wbb/schedule_master.parquet`: the list of games by season.
- `wbb/team_rosters/`: roster pages, parsed.

`NCAA_WBB_RAW_ROOT` says where that checkout is, and the scripts default to `../ncaa-wbb-hoops-raw`. It can also be
an address, which must end in `/wbb`: `https://raw.githubusercontent.com/sportsdataverse/ncaa-wbb-hoops-raw/main/wbb`.
Files then download one game at a time into `NCAA_WBB_CACHE`, which suits a test but not a whole season.
`team_rosters` needs the checkout on disk: from an address it builds nothing and the run still succeeds. `contest_id` stays text everywhere: never cast it to a number.

## Credentials

- Building needs none.
- Publishing needs the GitHub command line tool, `gh`, and a token in `GH_TOKEN`, `GITHUB_PAT` or `SDV_GH_TOKEN`, checked
  in that order. The publishing scripts also look in `~/.Renviron`.
- The weekly ratings job reads a proxy login from `~/.Renviron` to fetch Torvik's team ratings.

## Formats

- **Parquet** is written to `wbb/{dataset}/parquet/`, committed, and uploaded.
- **CSV** is gzipped (`.csv.gz`) and only uploaded. A plain CSV of one play-by-play season is close to GitHub's 2 GB
  limit for a release file.
- **RDS** is only uploaded. It needs an R installation that has the `arrow` package. If the first `Rscript` found lacks
  it, set `SDV_RSCRIPT` to one that has it. The daily publisher requires a fresh RDS, CSV.gz and Parquet for
  every requested dataset. An empty table or a missing format stops the batch before any public name changes.
  The historical single-dataset CLI still treats RDS conversion as optional.

## Publishing

`scripts/run_publish.sh` uses `--publish-current` for the whole season or a single `DATASET`. The daily cron runs
`scripts/cron_publish_current.sh` on a clean main branch and holds the shared lock through verification and push.
The CLI also uses the batch path for `--dataset all --publish`. Existing public release tags are required.

1. Build in a fresh directory and compare each format's SHA-256 with GitHub. A failed listing stops publication.
2. Check the shared API quota before uploading and again before renaming. A run can wait up to 70 minutes in
   total for quota resets and throttling. The next league can wait up to three hours for the shared lock.
3. Upload changes as `.sdv-next` files. Verify all pending digests and check that the original files have not
   changed. Keep the old files as `.sdv-previous` while switching names by asset ID. Data files go first,
   followed by release metadata. Verify the entire batch before removing backups or updating the producer tree.

GitHub renames files individually. A reader can see a brief gap or mixed versions during the switch. On failure
the publisher attempts to reverse the renames. A process kill or prolonged loss of API access can prevent rollback.
If a run fails, check the log for `ROLLBACK INCOMPLETE`, wait for quota and confirm the previous publisher has
exited. Rerun `bash scripts/cron_publish_current.sh YYYY` for the same season end year. Leave temporary assets in
place. The retry reuses verified uploads, repairs missing or stale files individually and skips matching files.
Check the final digest verification, producer push and exit code. Do not run a second publisher concurrently.

`scripts/run_historical_publish.sh` rebuilds and publishes every season, newest first:

| Setting | Default | Meaning |
|---|---|---|
| `START`, `END` | 2026, 2010 | Newest and oldest season |
| `DATASETS` | all | Table names, separated by spaces |
| `DRY_RUN=1` | off | Builds without uploading |
| `FORCE=1` | off | Builds seasons it would otherwise skip. Needed after a change to the build code |

- It skips a season only when the release already holds its Parquet and CSV files, and checks every release at the end.
- It can be stopped and started again.

`uv run python -m ncaa_wbb_data_build check` lists the seasons that are here but not on a release. A season counts as
published once its Parquet and CSV files are there: a missing RDS file is not reported. It ends with 1 when any season
is missing, and 2 when GitHub could not be read. Afterwards, run stage 99 so the coverage files match.

## Tests

`uv run pytest -q` needs no network. `tests/test_e2e.py` builds every table from real saved games in
`tests/fixtures/raw_root/wbb/` and checks that each file is written, has rows, keeps its columns after a round trip and
stores ids as text.

## Player name changes (`wbb/name_changes/`)

stats.ncaa.org re-renders roster and box pages with a player's **current** name,
while the play-by-play preserves the name **as it was at game time**. A player
who changes their name therefore never matches between `possessions` and
`team_rosters`, in any season, and no safe string rule bridges
`KATELYNN.LIMARDO -> KATELYNN.MARTIN`.

The `box_score` page binds both renderings to one numeric player id:

```text
shot JS   addShot(..., '... player_768547579 team_201', ...)
          "made by Miah Monahan(Eastern Ill.)"      <- game-time
dropdown  <option value="768547579">Miah Meyer      <- current
```

`ops/build_name_changes.py` extracts that binding across the whole raw tree:

```sh
uv run python ops/build_name_changes.py --league wbb
```

It reads a checkout on disk. If `NCAA_WBB_RAW_ROOT` is an address, add `--raw-root` with the path of a local one.

~3 minutes over 93,884 games -> 658 name-changes, written to
`wbb/name_changes/parquet/ncaa_wbb_name_changes.parquet`
(`season`, `team`, `name_game_time`, `name_current`, `n_games`).

**Known gap: 2019+ only.** The binding is the shot-chart JS, and shot charts
start in 2019 -- the same boundary that makes `shots` a 2019+ dataset. Earlier
seasons still benefit where a career spans the boundary (WBB 2018 +2.06pp,
2017 +0.72pp of fully-resolved possessions), but 2016 and older gain nothing.

Only rows whose two **coded** names differ are emitted; comparing raw HTML
strings yields false positives from entity/whitespace noise.

**Not yet a published dataset** -- it is a committed artifact consumed by the
sdv-py RAPM identity layer. Registering it in `config.REGISTRY` (and so on a
release tag) is a separate decision.

## RAPM (`ops/build_rapm.py`)

Feeds the hoop-explorer RAPM engine (`sportsdataverse.mbb.mbb_rapm`) from the
raw HTML. The engine consumes ES-derived lineup buckets -- 257 keys each --
which **no published dataset carries** (`possessions` is 56 flat columns,
`lineups` 77), so the buckets come from the chain that produces them:

```text
get_box_lineup -> create_lineup_data -> lineup_stats_buckets
  -> lineup_to_team_report -> build_player_context
  -> calc_player_weights / calc_lineup_outputs / slow_regression -> calculate_rapm
```

The call sequence is copied from sdv-py's committed end-to-end test, so the
bucket shape is right by construction rather than inferred.

`build_rapm.py` doesn't read `NCAA_WBB_RAW_ROOT`. It expects both repositories in one folder named `wehoop-dev`, and
`SDV_WORKSPACE_ROOT` is the folder above it (by default, worked out from where the script is).

```sh
uv run python ops/build_rapm.py --league wbb --season 2024 --workers 8
```

### Publishing it (`ops/publish_rapm.py`)

Stage 3. `build_rapm.py` emits a frame keyed on team plus a DISPLAY name; the
publisher attaches `season` / `team_id` / `player_id` / `person_id` and uploads
the `ncaa_wbb_rapm_within_team` release dataset via `sportsdataverse.release`.

```sh
# dry run (default) -- runs the full join and enforces the floor, uploads nothing
uv run python ops/publish_rapm.py --league wbb --rapm-dir ops/out

# publish
uv run python ops/publish_rapm.py --league wbb --rapm-dir ops/out --publish
```

**The estimand is WITHIN-TEAM**, not league-wide -- the tag name says so.
`ncaa_wbb_rapm` is the league-wide one, below.

Publishing is gated: a 99% id match-rate FLOOR that `--min-match-rate` may raise
but never lower, and a hard refusal when the name-change crosswalk is missing
(without it a renamed player silently becomes two `person_id`s and the match
rate cannot detect it). Ambiguity is nulled, never guessed.

Note `sportsdataverse_save` uploads but never CREATES a release -- the tag must
exist first (`gh release create`).

Each build also writes `ncaa_wbb_rapm_<season>.manifest.json` recording what the run actually
covered (partial flag, team/limit, games_processed vs games_available, teams
rated, rows). The publisher REFUSES a season whose manifest is missing, marks it
partial, shows a truncated run, or disagrees with the parquet's row count.

The filename suffix only proves a run was *declared* partial; it cannot prove a
run that claimed to be full actually finished. An interrupted full run writes
the canonical name with fewer teams and still clears the match-rate floor.

`--allow-unmanifested` covers the pre-manifest corpus only. It waives the proof
rather than supplying one, and never silences a manifest that says PARTIAL or
TRUNCATED.

~0.51 s/game single-threaded; 8 workers does a season in ~9 min.

**D-I scoping is on by default and is not cosmetic.** Rating every team that
appears on the floor wrecks the distribution, because non-D-I exhibition
opponents play one or two tracked games each:

| scope | n | mean | sd | max abs |
| --- | --- | --- | --- | --- |
| all teams | 5,836 | -1.85 | 5.07 | 33.3 |
| **D-I only** | **4,081** | **-0.16** | **2.18** | **9.4** |
| non-D-I | 1,755 | -6.08 | 6.98 | 33.3 |

D-I alone centres at ~0 with sd 2.18 -- the shape RAPM should have -- and the
leaderboard resolves to real elite players (Brink, Cardoso, Fulwiley, Ejim).
`--all-teams` disables the scope.

**This engine's RAPM is WITHIN-TEAM**: it apportions one team's performance
across its own players, a different estimand from league-wide RAPM. It has no outside check against Torvik or KenPom. Seasons 2010 to 2026 are published as
`ncaa_wbb_rapm_within_team`.

## League-wide RAPM (`ops/build_rapm_league.py`)

The LEAGUE-WIDE estimand ("Path B") -- one joint O/D ridge per season over
all D-I possessions (men's seasons with two usable seasons before them pool all
three, weighted 0.25, 0.5 and 1; women's seasons are fitted alone), published to `ncaa_{lg}_rapm` (the within-team dataset
above is a different estimand and a different tag; every league row carries
`estimand="league"`). Reads this repo's published `possessions` +
`team_rosters` + `name_changes` trees and the sdv-py modules
`mbb_ncaa_rapm_input` (identity) + `mbb_ncaa_rapm_league` (stints + solver;
league-blind -- WBB passes its own frames).

```sh
# stages 1-2: build + gates + completion manifest (per season or --all)
uv run python ops/build_rapm_league.py --league wbb --season 2024
uv run python ops/build_rapm_league.py --league wbb --all

# stage 3: dry run (default) revalidates every manifest; --publish uploads
uv run python ops/publish_rapm_league.py --league wbb
uv run python ops/publish_rapm_league.py --league wbb --publish
```

`--estimator pooled_spm` builds an unpublished candidate instead: three seasons for either
league, shrunk toward a box-score prior (`ops/rapm_box_prior.py`; also reads `player_box`).
It writes to `ops/out_league_pooled_spm`, and the publisher refuses every season recorded as
`pooled_spm`. A season without a full window falls back to `flat`, the fit that is published
anyway, so never point `--rapm-dir` at that folder. See `models/REGISTRY.md`.

Publishing is gated, floors frozen from the observed 2026-08-24 validation
sweep and NEVER lowered (`--min-spearman` may only raise): usable-possession
fraction >= 0.65 (this is what excludes the degenerate 2010 corpus),
intercept/HCA era bands (Spearman is scale-blind), and the external Torvik
team-aggregate gate -- Spearman(team_net, adjem) >= 0.93 (mbb) / 0.89 (wbb)
on >= 250 joined teams against `ops/oracle/ncaa_{lg}_torvik.parquet`
(provenance in `ops/oracle/README.md`). WBB 2011-2020 have no Torvik
women's oracle and publish via the explicit `UNGATED_SEASONS` allowlist
(internal gates still enforced). A failed season writes NOTHING; the
publisher refuses any season whose manifest is missing, gate-failed, or
inconsistent with the parquet (`check_run_manifest` + the league-gate
record), and enforces a median gated-Spearman >= 0.95 across the publish set when it
holds three or more externally gated seasons. With an even number of gated seasons it
tests the higher of the two middle values, not their average.

Since 2026-09-01 the producer also writes `orapm_se` / `drapm_se` / `rapm_net_se`
(in every `ncaa_wbb_rapm` asset, 2011-2027, since the 2026-12-26 republish), the ridge-POSTERIOR standard errors (additive columns; the coefficients are
unchanged). Gate 5 checks them on every season: `sigma2` era band, SE falls
with playing time (Spearman(possessions, `rapm_net_se`) <= -0.80 AND the
top-possession-decile median `rapm_net_se` strictly below the
bottom-decile median), and an odd/even-game split-half refit whose other-half
estimate must sit inside `2*sqrt(se_A^2 + se_B^2)` at >= 0.95 under the
posterior SE and inside [0.92, 0.98] under the sampling SE (the calibration
instrument; nominal 0.954). A full `--all` pass rewrites the evaluation card
`docs/models/ncaa_wbb_rapm_card.json` that `docs/models/rapm.qmd` renders.
