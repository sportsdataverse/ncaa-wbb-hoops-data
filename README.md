# **ncaa-wbb-hoops-data** <a href='https://py.sportsdataverse.org'><img alt="sportsdataverse-py logo" src='https://raw.githubusercontent.com/sportsdataverse/sportsdataverse-py/main/docs/static/img/sdv-py-logo.png' align="right" width="20%" min-width="100px"/></a>

**Season tables of NCAA Division I women's basketball, 2009-10 to the current season.**

<!-- badges: start -->

[![tests](https://img.shields.io/github/actions/workflow/status/sportsdataverse/ncaa-wbb-hoops-data/tests.yml?branch=main&label=tests&logo=github&style=for-the-badge)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/tests.yml?query=branch%3Amain)
[![models](https://img.shields.io/github/actions/workflow/status/sportsdataverse/ncaa-wbb-hoops-data/ncaa_wbb_models.yml?branch=main&label=models&logo=github&style=for-the-badge)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/ncaa_wbb_models.yml?query=branch%3Amain)
[![orphan scripts](https://img.shields.io/github/actions/workflow/status/sportsdataverse/ncaa-wbb-hoops-data/orphan_scripts.yml?branch=main&label=orphan%20scripts&logo=github&style=for-the-badge)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/orphan_scripts.yml?query=branch%3Amain)
[![License: CC BY 4.0](https://img.shields.io/badge/License-CC%20BY%204.0-blue.svg?style=for-the-badge)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/blob/main/LICENSE)
[![Contributors](https://img.shields.io/github/contributors/sportsdataverse/ncaa-wbb-hoops-data?style=for-the-badge)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/graphs/contributors)
[![GitHub stars](https://img.shields.io/github/stars/sportsdataverse/ncaa-wbb-hoops-data?logo=github&style=for-the-badge)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data)
[![X Follow](https://img.shields.io/twitter/follow/SportsDataverse?color=blue&label=%40SportsDataverse&logo=x&style=for-the-badge)](https://x.com/SportsDataverse)

<!-- badges: end -->

Play-by-play, box scores, five-player lineups, possessions, shots, rosters and player ratings, built from the
stats.ncaa.org pages saved in [`ncaa-wbb-hoops-raw`](https://github.com/sportsdataverse/ncaa-wbb-hoops-raw). This
repository makes no requests to that site. Ids are the ones stats.ncaa.org uses, with ESPN ids beside them where a match
was found. For ESPN's own tables, see [`wehoop-wbb-data`](https://github.com/sportsdataverse/wehoop-wbb-data).

It is an unofficial dataset. A few games have no page on the site, so a season can be short of its schedule.

## **Pipeline diagram**

```mermaid
flowchart LR
  RAW[ncaa-wbb-hoops-raw<br/>one parsed file per game] -->|05 to 08, 10 to 14| G[pbp, player_box, team_box,<br/>lineups, possessions, shots,<br/>linescore, team_stats, officials]
  RAW -->|02, 04, 09| D[schedule, rosters,<br/>matchup_stints]
  RAW -->|03, roster files| T[team_rosters]
  PY[sportsdataverse-py<br/>team id table] -->|01| I[team_ids]
  G --> P[wbb/dataset/parquet<br/>committed here]
  D --> P
  T --> P
  I --> P
  P -->|99 schedule master| C[coverage files]
  P -->|model 01| R1[league-wide RAPM]
  RAW -->|model 02| R2[within-team RAPM]
  P --> REL[sportsdataverse-data releases]
  R1 --> REL
  R2 --> REL
  REL --> U[wehoop and sportsdataverse-py]
```

## **What it produces**

Each name links to a page with every column and what it means. Every table starts in 2010, except `shots` (2019)
and `linescore`, `team_stats` and `officials` (2027).

<!-- BEGIN GENERATED: datasets -->

| NN | dataset | type | one row is | built from | release |
|---|---|---|---|---|---|
| 01 | [`team_ids`](docs/datasets/team_ids.md) | derived | One Division I team in one season. | The `ncaa_wbb_team_ids` table that ships with sportsdataverse-py. It reads no games. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_team_ids%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 02 | [`schedule`](docs/datasets/schedule.md) | derived | One game with play-by-play: the two teams, the date and the final score. | The `pbp` family of each parsed game, since the parsed files have no schedule of their own. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_schedule%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 03 | [`team_rosters`](docs/datasets/team_rosters.md) | derived | One player on one team's season roster. | The roster pages captured in ncaa-wbb-hoops-raw, not the parsed games. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_team_rosters%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 04 | [`rosters`](docs/datasets/rosters.md) | derived | One player who appears in a team's box scores in the season, with the number of games. | The `player_box` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_rosters%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 05 | [`pbp`](docs/datasets/pbp.md) | direct | One event of a game. | The `pbp` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_pbp%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 06 | [`player_box`](docs/datasets/player_box.md) | direct | One player in one game. | The `player_box` family of each parsed game, counted from its plays. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_player_box%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 07 | [`team_box`](docs/datasets/team_box.md) | direct | One team in one game. | The `team_box` family of each parsed game, counted from its plays. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_team_box%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 08 | [`lineups`](docs/datasets/lineups.md) | direct | One stint of one team's five players: from one substitution of theirs to the next. | The `lineups` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_lineups%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 09 | [`matchup_stints`](docs/datasets/matchup_stints.md) | derived | One stretch of a game with the same ten players on the floor. | The `pbp` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_matchup_stints%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 10 | [`possessions`](docs/datasets/possessions.md) | direct | One possession of a game. | The `possessions` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_possessions%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 11 | [`shots`](docs/datasets/shots.md) | direct | One field-goal attempt on the shot chart, with where it was taken. | The `shots` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_shots%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 12 | [`linescore`](docs/datasets/linescore.md) | direct | One team in one period of a game, with the points it scored. | The `linescore` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_linescore%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 13 | [`team_stats`](docs/datasets/team_stats.md) | direct | One team stat of a game, for the whole game or one period, with both teams' values. | The `team_stats` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_team_stats%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 14 | [`officials`](docs/datasets/officials.md) | direct | One official who worked a game. | The `officials` family of each parsed game. | ![updated](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fsportsdataverse%2Fsportsdataverse-data%2Freleases%2Fdownload%2Fncaa_wbb_officials%2Ftimestamp.json&query=%24.last_updated&label=updated&style=flat-square) |
| 99 | *(schedule master)* | cross-dataset | Not a dataset: an index of which contest has which data. | All of the above; see below. | |

<!-- END GENERATED: datasets -->

Two player ratings are built from those tables:

| Stage | Release | What a row is | Seasons |
|---|---|---|---|
| model 01 | [`ncaa_wbb_rapm`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_rapm) | A player's rating on one league-wide scale | 2011 on |
| model 02 | [`ncaa_wbb_rapm_within_team`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_rapm_within_team) | A player's share of their own team's results | 2010 to 2026 |

- Seasons are the ending year: 2026 is the 2025-26 season.
- Each release has one Parquet, one gzipped CSV and usually one RDS file per season (a failed RDS conversion doesn't
  stop a publish), such as
  `ncaa_wbb_player_box_2026.parquet`. The Parquet files for stages 01 to 14 are also committed here, under
  `wbb/{dataset}/parquet/`.
- The two ratings answer different questions. Use `ncaa_wbb_rapm` to compare players on different teams, and
  `ncaa_wbb_rapm_within_team` only to compare teammates.
- `wbb/ncaa_wbb_schedule_coverage.parquet` (stage 99) gives the share of each season's games found in each table.
  Beside it, `ncaa_wbb_schedule_master.parquet` has every listed game, and `ncaa_wbb_games_in_data_repo.parquet` those with
  data.

### **Join keys**

stats.ncaa.org ids are text and are not ESPN ids. To join ESPN tables, use the `espn_*` columns, and cast them to
integers first.

| column | joins to |
| --- | --- |
| `contest_id` | stats.ncaa.org game id. `schedule` has one row per game; every per-game dataset keys on it. |
| `player_id`, `player_1_id` / `player_2_id`, `home_N_player_id` / `away_N_player_id`, `shots.shooter_player_id` | stats.ncaa.org player id; joins `team_rosters.player_id`. `team_rosters` has one row per player per team per season, and stats.ncaa.org issues new player and team ids every season (no 2025 id recurs in 2026), so these join only within the same season. |
| `*_ncaa_team_id`, `shots.ncaa_team_id` | stats.ncaa.org team id; joins `team_rosters.team_id`. Season-specific, like `player_id`. |
| `lineup_key`, `matchup_stints.home_lineup_key` / `away_lineup_key` | joins `lineups.lineup_key`. The key names a team's five-player unit, not a game or stint: `lineups` has one row per unit per stint (unique on `contest_id` + `team` + `stint_num`), so a key recurs across games (up to 36 in 2025) and within a game (up to 15 stints). A join on `lineup_key` alone, or on `contest_id` + `lineup_key`, multiplies rows; aggregate `lineups` to the grain you need first. |
| `espn_game_id` | ESPN game id; joins `game_id` in `wehoop-wbb-data` (`schedules`, `pbp`, `team_box`, ...). |
| `*_espn_team_id`, `shots.espn_team_id` | ESPN team id; joins `team_id` in `wehoop-wbb-data`. |

## **Usage**

### **Load a table**

With [`sportsdataverse-py`](https://py.sportsdataverse.org):

```python
from sportsdataverse.wbb import load_ncaa_wbb_player_box, load_ncaa_wbb_rapm

box = load_ncaa_wbb_player_box(seasons=[2026])
box.shape  # (121918, 125)

ratings = load_ncaa_wbb_rapm(seasons=[2026])
ratings.shape  # (4596, 11)
```

With [`wehoop`](https://wehoop.sportsdataverse.org):

```r
box <- wehoop::load_ncaa_wbb_player_box(seasons = 2026)
```

Every release above has a loader in both packages, named `load_` and then the release name, except `linescore`,
`team_stats` and `officials`, which have none yet.

### **Build a season**

Clone [`ncaa-wbb-hoops-raw`](https://github.com/sportsdataverse/ncaa-wbb-hoops-raw) beside this repository, or set
`NCAA_WBB_RAW_ROOT` to a copy elsewhere.

```sh
uv sync --frozen
SEASON=2026 bash scripts/run_build.sh                 # all fourteen tables, written to wbb/, no upload
SEASON=2026 DATASET=shots bash scripts/run_build.sh   # one table
uv run python python/ncaa_wbb_99_schedule_master_creation.py --raw-root "${NCAA_WBB_RAW_ROOT:-../ncaa-wbb-hoops-raw}"   # then refresh the coverage files
```

| To do this | Run | Uploads? |
|---|---|---|
| Build and publish one season | `SEASON=2026 bash scripts/run_publish.sh` | **Yes**, it replaces that season's files |
| Compare the seasons here with the releases | `uv run python -m ncaa_wbb_data_build check` | No, but it needs `gh` signed in |
| Rebuild the whole history | `START=2027 FORCE=1 DRY_RUN=1 bash scripts/run_historical_publish.sh` | **Yes** without `DRY_RUN=1` |
| Build one season of league-wide RAPM | `uv run python ops/build_rapm_league.py --league wbb --season 2026` | No |

No table is built from another table's output, so any one can be built alone.
[docs/BUILDING.md](docs/BUILDING.md) has the credentials, the file formats, the ratings and the checks they must pass.

## **Repository layout**

<!-- BEGIN GENERATED: layout -->

```
ncaa-wbb-hoops-data/
├── docs/   # explainers, model reports and dataset docs
│   └── models/
├── models/   # model artifacts, cards and the registry
├── ops/   # cron definitions and runbooks
│   ├── experiments/
│   ├── oracle/
│   ├── build_name_changes.py
│   ├── build_rapm.py
│   ├── build_rapm_league.py
│   ├── publish_rapm.py
│   ├── publish_rapm_league.py
│   └── refresh_torvik_oracle.py
├── python/   # Python pipeline stages, numbered in build order
│   ├── ncaa_wbb_data_build/
│   ├── ncaa_wbb_01_team_ids_creation.py
│   ├── ncaa_wbb_02_schedule_creation.py
│   ├── ncaa_wbb_03_team_rosters_creation.py
│   ├── ncaa_wbb_04_rosters_creation.py
│   ├── ncaa_wbb_05_pbp_creation.py
│   ├── ncaa_wbb_06_player_box_creation.py
│   ├── ncaa_wbb_07_team_box_creation.py
│   ├── ncaa_wbb_08_lineups_creation.py
│   ├── ncaa_wbb_09_matchup_stints_creation.py
│   ├── ncaa_wbb_10_possessions_creation.py
│   ├── ncaa_wbb_11_shots_creation.py
│   ├── ncaa_wbb_12_linescore_creation.py
│   ├── ncaa_wbb_13_team_stats_creation.py
│   ├── ncaa_wbb_14_officials_creation.py
│   ├── ncaa_wbb_99_schedule_master_creation.py
│   ├── ncaa_wbb_model_01_rapm_league.py
│   └── ncaa_wbb_model_02_rapm_within_team.py
├── scripts/   # bash drivers (the daily/weekly entry points)
│   ├── cron_publish_current.sh
│   ├── cron_weekly_rapm_league.sh
│   ├── ncaa_wbb_models.sh
│   ├── render_model_docs.sh
│   ├── run_build.sh
│   ├── run_historical_publish.sh
│   └── run_publish.sh
├── tests/   # test suite
│   ├── fixtures/
│   ├── test_build.py
│   ├── test_cli.py
│   ├── test_config.py
│   ├── test_derived.py
│   ├── test_e2e.py
│   ├── test_ingest.py
│   ├── test_io.py
│   ├── test_model_manifest.py
│   ├── test_model_registry.py
│   ├── test_publish.py
│   ├── test_rapm_leakage_boundary.py
│   ├── test_rapm_stabilization_guards.py
│   ├── test_rds.py
│   ├── test_release_sidecars.py
│   ├── test_reshapers.py
│   └── … 2 more
└── wbb/
    ├── lineups/
    ├── matchup_stints/
    ├── name_changes/
    ├── pbp/
    ├── player_box/
    ├── possessions/
    ├── rosters/
    ├── schedule/
    └── … 4 more
```

<!-- END GENERATED: layout -->

## **Reports & explainers**

- [Building and publishing](docs/BUILDING.md): inputs, formats, the history rebuild, player name changes and both ratings.
- [League-wide RAPM](docs/models/rapm.md): how the rating is fitted and how it compares with Torvik's team ratings.

<!-- BEGIN GENERATED: reports -->

| Report | What it is | Last updated |
|---|---|---|
| [Model registry](models/REGISTRY.md) | model | artifact | gates | retrain, one row per published model | 2026-12-25 |
| [Model reports & cards](docs/models/) | 1 files, one per item | 2026-12-25 |

<!-- END GENERATED: reports -->

## **Automation & status**

GitHub runs the tests, and rebuilds league-wide RAPM every April 20 without publishing it. In season, two scripts run
on a server: `scripts/cron_publish_current.sh` builds, publishes and commits the current season every morning, and
`scripts/cron_weekly_rapm_league.sh` refreshes the ratings on Mondays. The commit subject,
"NCAA WBB Data Update (Start: YYYY End: YYYY)", is read by other tools, so keep its form.

<!-- BEGIN GENERATED: status -->

| workflow | schedule | last run |
|---|---|---|
| [![ncaa_wbb_models.yml](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/ncaa_wbb_models.yml/badge.svg)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/ncaa_wbb_models.yml) | day 20 06:00 UTC in Apr | never run |
| [![orphan_scripts.yml](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/orphan_scripts.yml/badge.svg)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/orphan_scripts.yml) | on push / PR / dispatch | 2026-12-25 |
| [![tests.yml](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/tests.yml/badge.svg)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data/actions/workflows/tests.yml) | on push / PR / dispatch | 2026-12-25 |

| release tag | assets | size | last publish |
|---|---:|---:|---|
| [`ncaa_wbb_team_ids`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_team_ids) | 58 | 0.2 MB | 2026-12-25 |
| [`ncaa_wbb_schedule`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_schedule) | 58 | 3.0 MB | 2026-12-25 |
| [`ncaa_wbb_team_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_team_rosters) | 58 | 9.3 MB | 2026-12-25 |
| [`ncaa_wbb_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_rosters) | 58 | 3.3 MB | 2026-12-25 |
| [`ncaa_wbb_pbp`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_pbp) | 58 | 3,609.7 MB | 2026-12-25 |
| [`ncaa_wbb_player_box`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_player_box) | 58 | 433.8 MB | 2026-12-25 |
| [`ncaa_wbb_team_box`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_team_box) | 58 | 65.6 MB | 2026-12-25 |
| [`ncaa_wbb_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_lineups) | 58 | 801.6 MB | 2026-12-25 |
| [`ncaa_wbb_matchup_stints`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_matchup_stints) | 58 | 483.0 MB | 2026-12-25 |
| [`ncaa_wbb_possessions`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_possessions) | 58 | 755.2 MB | 2026-12-25 |
| [`ncaa_wbb_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_shots) | 31 | 249.3 MB | 2026-12-25 |
| [`ncaa_wbb_rapm`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_rapm) | 55 | 11.6 MB | 2026-12-22 |
| [`ncaa_wbb_rapm_within_team`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/ncaa_wbb_rapm_within_team) | 55 | 9.4 MB | 2026-08-24 |

<!-- END GENERATED: status -->

## **Consumers**

- **R:** [wehoop](https://wehoop.sportsdataverse.org)
- **Python:** [sportsdataverse-py](https://py.sportsdataverse.org)

Related repositories:

- [ncaa-wbb-hoops-raw (saved pages and parsed games)](https://github.com/sportsdataverse/ncaa-wbb-hoops-raw)
- [ncaa-mbb-hoops-data (the men's twin)](https://github.com/sportsdataverse/ncaa-mbb-hoops-data)
- [wehoop-wbb-data (ESPN women's college basketball)](https://github.com/sportsdataverse/wehoop-wbb-data)
- [sportsdataverse-data (holds the release files)](https://github.com/sportsdataverse/sportsdataverse-data)

## **Stage inventory**

The numbers are a reading order. Stages 01 to 14 are run as `<script> build --season 2026`, with `--publish` to
upload. The two rating stages take `--league` and `--season` and have their own publishers in `ops/`:

- `python/ncaa_wbb_01_team_ids_creation.py`
- `python/ncaa_wbb_02_schedule_creation.py`
- `python/ncaa_wbb_03_team_rosters_creation.py`
- `python/ncaa_wbb_04_rosters_creation.py`
- `python/ncaa_wbb_05_pbp_creation.py`
- `python/ncaa_wbb_06_player_box_creation.py`
- `python/ncaa_wbb_07_team_box_creation.py`
- `python/ncaa_wbb_08_lineups_creation.py`
- `python/ncaa_wbb_09_matchup_stints_creation.py`
- `python/ncaa_wbb_10_possessions_creation.py`
- `python/ncaa_wbb_11_shots_creation.py`
- `python/ncaa_wbb_12_linescore_creation.py`
- `python/ncaa_wbb_13_team_stats_creation.py`
- `python/ncaa_wbb_14_officials_creation.py`
- `python/ncaa_wbb_99_schedule_master_creation.py` (every season, no arguments needed)
- `python/ncaa_wbb_model_01_rapm_league.py`
- `python/ncaa_wbb_model_02_rapm_within_team.py`

## **Maintainer setup**

```sh
uv sync --frozen
uv run --no-sync pytest -q          # offline, on real saved games
uv run --no-sync ruff check python/ tests/
(for f in scripts/*.sh; do bash -n "$f" || exit 1; done)
```

Parser fixes go in `sportsdataverse-py`. Then move the commit pinned in `pyproject.toml` and run
`uv lock --upgrade-package sportsdataverse`.

## **The SportsDataverse**

`ncaa-wbb-hoops-data` is part of the [SportsDataverse](https://sportsdataverse.org/), a set of
open-source packages for sports data. It builds the `ncaa_wbb_*` release files that `wehoop` and `sportsdataverse-py` load.

| Package | Sport / Scope |
|---|---|
| [**cfbfastR**](https://cfbfastR.sportsdataverse.org/) | College football |
| [**hoopR**](https://hoopR.sportsdataverse.org/) | Men's basketball (NBA and NCAA) |
| [**wehoop**](https://wehoop.sportsdataverse.org/) | Women's basketball (WNBA and NCAA) |
| [**fastRhockey**](https://fastRhockey.sportsdataverse.org/) | Hockey (NHL and PWHL) |
| [**baseballr**](https://billpetti.github.io/baseballr/) | Baseball (MLB, MiLB, NCAA) |
| [**softballR**](https://github.com/sportsdataverse/softballR) | College softball |
| [**oddsapiR**](https://oddsapiR.sportsdataverse.org/) | Sports betting odds |
| [**recruitR**](https://recruitR.sportsdataverse.org/) | College football recruiting |
| [**usfootballR**](https://usfootballR.sportsdataverse.org/) | US soccer |
| [**cfbseedR**](https://cfbseedR.sportsdataverse.org/) · [**cfb4th**](https://cfb4th.sportsdataverse.org/) | CFB playoff simulation · fourth-down decisions |
| [**cfbplotR**](https://cfbplotR.sportsdataverse.org/) · [**sdvplotR**](https://sdvplotR.sportsdataverse.org/) · [**sportyR**](https://sportyR.sportsdataverse.org/) | Logos, colors, tables · playing surfaces |
| [**sportsdataverse-R**](https://r.sportsdataverse.org/) | Umbrella R metapackage |
| [**sportsdataverse-py**](https://py.sportsdataverse.org/) · [**sportsdataverse.js**](https://js.sportsdataverse.org/) | Python and Node.js |

See the full ecosystem at [sportsdataverse.org](https://sportsdataverse.org/).

## **Follow the [SportsDataverse](https://x.com/SportsDataverse) on X and star this repo**

[![X Follow](https://img.shields.io/twitter/follow/SportsDataverse?color=blue&label=%40SportsDataverse&logo=x&style=for-the-badge)](https://x.com/SportsDataverse)

[![GitHub stars](https://img.shields.io/github/stars/sportsdataverse/ncaa-wbb-hoops-data.svg?color=eee&logo=github&style=for-the-badge&label=Star%20ncaa--wbb--hoops--data&maxAge=2592000)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data)

## **Our Authors**

- [Saiem Gilani](https://x.com/saiemgilani)
  <a href="https://x.com/saiemgilani" target="blank"><img src="https://img.shields.io/twitter/follow/saiemgilani?color=blue&label=%40saiemgilani&logo=x&style=for-the-badge" alt="@saiemgilani" /></a>
  <a href="https://github.com/saiemgilani" target="blank"><img src="https://img.shields.io/github/followers/saiemgilani?color=eee&logo=Github&style=for-the-badge" alt="@saiemgilani" /></a>

## **Citations**

To cite this data in publications, please use:

```bibtex
@misc{ncaa_wbb_hoops_data,
  author = {Gilani, Saiem},
  title = {ncaa-wbb-hoops-data: NCAA women's basketball data for the SportsDataverse},
  url = {https://github.com/sportsdataverse/ncaa-wbb-hoops-data},
  year = {2026}
}
```

## **License**

The data in this repository and its releases is licensed under the [Creative Commons Attribution 4.0 International license (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/); see [LICENSE](LICENSE). You may share and adapt SportsDataverse's part of it for any purpose, including commercially, as long as you give credit. Suggested credit: "Data: SportsDataverse (sportsdataverse.org), CC BY 4.0."

The license covers SportsDataverse's rights in the data: how it was collected, cleaned, joined and modeled. It doesn't grant rights a source holds itself, such as league or team names and logos or a provider's own terms, and it doesn't cover betting lines or odds that appear in the data.

How this applies to private research, commercial use and upstream providers' terms: see [DATA-USE.md](https://github.com/sportsdataverse/sportsdataverse-data/blob/main/DATA-USE.md).
