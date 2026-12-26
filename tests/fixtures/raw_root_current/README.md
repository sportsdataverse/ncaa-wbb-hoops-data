# Current games, as published

`../raw_root` was parsed before the player and team ids, the order repairs and the
rebuilt scores were added. `test_schemas.py` needs a game that has them.

Copied unchanged from ncaa-wbb-hoops-raw `main` on 2026-12-25:

- `wbb/json/6464787.json.gz`: New Hampshire at Vermont, January 3, 2026. It has a shot chart, an ESPN id and a
  repaired rebound, so every column is filled and has its real type.
- `wbb/team_rosters/2026/609944.json`: Vermont's roster.
- `wbb/json/6607281.json.gz`: Lindenwood at Colorado State, November 2, 2026. No 2025-26 game has its officials stored,
  so the `linescore`, `team_stats` and `officials` types and values are checked on this one.

`wbb/wbb_schedule_master.parquet` was written by hand: one row for each contest.

When the parser adds, drops or retypes a column, copy the game again, run the
test, and bring `schemas.py` and `column_descriptions.yaml` up to date with it.
