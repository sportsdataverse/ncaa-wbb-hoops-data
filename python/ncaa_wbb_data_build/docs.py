"""Writes the dataset pages (docs/datasets/) and the table in README.md.

One page a dataset: what a row is, which file builds it, the release it goes
to, how to load it and what every column means. The columns come from
``schemas.py`` and their meaning from ``column_descriptions.yaml``. Nothing on a
page moves with the nightly publish (the "updated" badge reads the release when
the page is viewed), so ``--check`` compares whole files.

    uv run python -m ncaa_wbb_data_build.docs            # write the pages
    uv run python -m ncaa_wbb_data_build.docs --check    # fail if one is stale
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from ncaa_wbb_data_build.config import PKG_FUNCTION, REGISTRY
from ncaa_wbb_data_build.schemas import SCHEMAS

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs" / "datasets"
RELEASES = "https://github.com/sportsdataverse/sportsdataverse-data/releases"
BEGIN = "<!-- BEGIN GENERATED: datasets -->"
END = "<!-- END GENERATED: datasets -->"


@dataclass(frozen=True)
class Page:
    """The hand-written part of a page."""

    row: str  # what one row is
    source: str  # what it is built from
    first_season: int = 2010
    notes: str = ""
    has_loader: bool = True  # False until sportsdataverse-py ships load_ncaa_wbb_<dataset>()


_NO_IDS_2010 = "In 2010 the team ids and `espn_game_id` are null in every row."

PAGES: dict[str, Page] = {
    "team_ids": Page(
        row="One Division I team in one season.",
        source="The `ncaa_wbb_team_ids` table that ships with sportsdataverse-py. It reads no games.",
        notes="A team's stats.ncaa.org id is new every season. Join on `season` and `id` together.",
    ),
    "schedule": Page(
        row="One game with play-by-play: the two teams, the date and the final score.",
        source="The `pbp` family of each parsed game, since the parsed files have no schedule of their own.",
        notes=(
            "A game without play-by-play is not here. `wbb/ncaa_wbb_schedule_master.parquet` in this repository"
            " lists every contest stats.ncaa.org knows."
        ),
    ),
    "team_rosters": Page(
        row="One player on one team's season roster.",
        source="The roster pages captured in ncaa-wbb-hoops-raw, not the parsed games.",
    ),
    "rosters": Page(
        row="One player who appears in a team's box scores in the season, with the number of games.",
        source="The `player_box` family of each parsed game.",
        notes="It covers teams outside Division I too. For height, class and hometown use `team_rosters`.",
    ),
    "pbp": Page(
        row="One event of a game.",
        source="The `pbp` family of each parsed game.",
        notes=(
            "Sort by `contest_id` and `game_play_number` for the order of play. Flags such as"
            " `points_in_paint` come from tags that older pages do not have; there they are null, not false."
            f" {_NO_IDS_2010}"
        ),
    ),
    "player_box": Page(
        row="One player in one game.",
        source="The `player_box` family of each parsed game, counted from its plays.",
        notes=(
            "The ending of a column says which part of the game it counts: `_trans` transition possessions,"
            " `_half` halfcourt possessions, `_ast` assisted and `_unast` unassisted shots."
            f" {_NO_IDS_2010}"
        ),
    ),
    "team_box": Page(
        row="One team in one game.",
        source="The `team_box` family of each parsed game, counted from its plays.",
        notes=f"Columns that start with `d_` are the opponent's. {_NO_IDS_2010}",
    ),
    "lineups": Page(
        row="One stint of one team's five players: from one substitution of theirs to the next.",
        source="The `lineups` family of each parsed game.",
        notes=(
            "Columns that start with `opp_` are the opponent's during the stint. Add up a five's stints by"
            " `lineup_key`. The counts that can be null mean 0 there."
        ),
    ),
    "matchup_stints": Page(
        row="One stretch of a game with the same ten players on the floor.",
        source="The `pbp` family of each parsed game.",
        notes=(
            "`home_lineup_key` and `away_lineup_key` join to `lineup_key` in `lineups`; about nine in ten of the"
            " 2025-26 stints find each five there."
        ),
    ),
    "possessions": Page(
        row="One possession of a game.",
        source="The `possessions` family of each parsed game.",
        notes=(
            "The scores are those after the possession's first event. `pts` is what the possession brought."
            f" {_NO_IDS_2010}"
        ),
    ),
    "shots": Page(
        row="One field-goal attempt on the shot chart, with where it was taken.",
        source="The `shots` family of each parsed game.",
        first_season=2019,
        notes="stats.ncaa.org has shot charts from 2018-19 on.",
    ),
    "linescore": Page(
        row="One team in one period of a game, with the points it scored.",
        source="The `linescore` family of each parsed game.",
        first_season=2027,
        notes="A game has these rows once its page's box score tab has been captured and the game parsed after that; games without it are left out.",
        has_loader=False,
    ),
    "team_stats": Page(
        row="One team stat of a game, for the whole game or one period, with both teams' values.",
        source="The `team_stats` family of each parsed game.",
        first_season=2027,
        notes="A game has these rows once its page's team stats tab has been captured and the game parsed after that; games without it are left out. The values are text, as the page prints them.",
        has_loader=False,
    ),
    "officials": Page(
        row="One official who worked a game.",
        source="The `officials` family of each parsed game.",
        first_season=2027,
        notes="A game has these rows once its page's officials tab has been captured and the game parsed after that; games without it are left out.",
        has_loader=False,
    ),
}


@lru_cache(maxsize=1)
def _store() -> dict[str, dict[str, str]]:
    import yaml  # a dev dependency: only this module needs it

    text = Path(__file__).with_name("column_descriptions.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text)


def describe(dataset: str, column: str) -> str:
    """The meaning of a column: the dataset's own text, else the shared one, else ``""``."""
    store = _store()
    return store[dataset].get(column) or store["shared"].get(column, "")


def builder(dataset: str) -> str:
    """Repo path of the numbered script that builds the dataset."""
    (path,) = (REPO_ROOT / "python").glob(f"ncaa_wbb_[0-9][0-9]_{dataset}_creation.py")
    return f"python/{path.name}"


def _updated_badge(tag: str) -> str:
    asset = quote(f"{RELEASES}/download/{tag}/timestamp.json", safe="")
    return (
        f"![updated](https://img.shields.io/badge/dynamic/json?url={asset}"
        "&query=%24.last_updated&label=updated&style=flat-square)"
    )


def _loader(dataset: str) -> str:
    return re.sub(r".*\.(load_\w+)\(\).*", r"\1", PKG_FUNCTION[REGISTRY[dataset].tag])


def _example(dataset: str) -> str:
    """How to read the dataset: its Python loader, or the release file while it has none."""
    if PAGES[dataset].has_loader:
        loader = _loader(dataset)
        return f"from sportsdataverse.wbb import {loader}\n\n{dataset} = {loader}(seasons=[2026])"
    spec, season = REGISTRY[dataset], PAGES[dataset].first_season
    url = f"{RELEASES}/download/{spec.tag}/{spec.stem}_{season}.parquet"
    return f'import polars as pl\n\n{dataset} = pl.read_parquet(\n    "{url}"\n)'


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def dataset_page(dataset: str) -> str:
    """The whole Markdown page of one dataset."""
    spec, page = REGISTRY[dataset], PAGES[dataset]
    script = builder(dataset)
    columns = "\n".join(
        f"| `{name}` | {dtype.__name__} | {_cell(describe(dataset, name))} |"
        for name, dtype in SCHEMAS[dataset].items()
    )
    notes = f"\n{page.notes}\n" if page.notes else ""
    return f"""<!-- Generated by python/ncaa_wbb_data_build/docs.py. Do not edit by hand. -->

# {dataset}

{page.row}
{notes}
| | |
|---|---|
| Release | [`{spec.tag}`]({RELEASES}/tag/{spec.tag}) {_updated_badge(spec.tag)} |
| Files | `{spec.stem}_{{season}}`, as `.parquet` and `.csv.gz`, and `.rds` when the build machine can write it |
| Seasons | {page.first_season} on, named for the year a season ends in |
| Built by | [`{script}`](../../{script}) |
| Built from | {page.source} |
| Rows by season | [`wbb/{dataset}/manifest.csv`](../../wbb/{dataset}/manifest.csv) |
| How often | The current season every night while it is on; a past season when it is rebuilt. |

```python
{_example(dataset)}
```

## Columns

{len(SCHEMAS[dataset])} columns, with their Polars types.

| column | type | meaning |
|---|---|---|
{columns}
"""


def summary_table() -> str:
    """The table between the markers in README.md."""
    rows = [
        f"| {builder(d).split('_')[2]} | [`{d}`](docs/datasets/{d}.md) | {'direct' if spec.family else 'derived'} "
        f"| {PAGES[d].row} | {PAGES[d].source} | {_updated_badge(spec.tag)} |"
        for d, spec in REGISTRY.items()
    ]
    head = ["| NN | dataset | type | one row is | built from | release |", "|---|---|---|---|---|---|"]
    rows.append(
        "| 99 | *(schedule master)* | cross-dataset | Not a dataset: an index of which contest has which data. "
        "| All of the above; see below. | |"
    )
    return "\n".join([*head, *rows])


def outputs() -> dict[Path, str]:
    """Every generated file and the text it should have."""
    readme = REPO_ROOT / "README.md"
    before, rest = readme.read_text(encoding="utf-8").split(BEGIN)
    after = rest.split(END)[1]
    wanted = {DOCS_DIR / f"{d}.md": dataset_page(d) for d in REGISTRY}
    wanted[readme] = f"{before}{BEGIN}\n\n{summary_table()}\n\n{END}{after}"
    return wanted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the dataset pages and the README table.")
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if a file is stale")
    args = parser.parse_args(argv)

    wanted = outputs()
    stale = [p for p, text in wanted.items() if not p.exists() or p.read_text(encoding="utf-8") != text]
    if args.check:
        for path in stale:
            print(f"::error ::{path.relative_to(REPO_ROOT)} is stale; run `python -m ncaa_wbb_data_build.docs`")
        return 1 if stale else 0
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    for path in stale:
        path.write_text(wanted[path], encoding="utf-8", newline="\n")
    print(f"{len(stale)} of {len(wanted)} files written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
