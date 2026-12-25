"""Tests for cli.py -- build subcommand, hermetic (real fixtures, no network, no gh)."""

from pathlib import Path

import polars as pl
import pytest

from ncaa_wbb_data_build.cli import main
from ncaa_wbb_data_build.config import REGISTRY

RAW_ROOT = str(Path(__file__).parent / "fixtures" / "raw_root")


def test_build_help_exits_zero():
    with pytest.raises(SystemExit) as exc:
        main(["build", "--help"])
    assert exc.value.code == 0


def test_build_dataset_shots(tmp_path: Path):
    rc = main(
        [
            "build",
            "--dataset",
            "shots",
            "--season",
            "2025",
            "--base",
            str(tmp_path),
            "--raw-root",
            RAW_ROOT,
        ]
    )
    assert rc == 0
    pq = tmp_path / "wbb" / "shots" / "parquet" / "ncaa_wbb_shots_2025.parquet"
    assert pq.exists()
    assert pl.read_parquet(pq).height > 0


def test_build_dataset_all(tmp_path: Path):
    rc = main(
        [
            "build",
            "--dataset",
            "all",
            "--season",
            "2025",
            "--base",
            str(tmp_path),
            "--raw-root",
            RAW_ROOT,
        ]
    )
    assert rc == 0
    for dataset in REGISTRY:
        pq = tmp_path / "wbb" / dataset / "parquet" / f"{REGISTRY[dataset].stem}_2025.parquet"
        # the fixture games were parsed before the page's other tabs were stored, so those write nothing
        expected = dataset not in {"linescore", "team_stats", "officials"}
        assert pq.exists() is expected, f"{dataset}: parquet {'missing' if expected else 'written for no rows'}"


def test_build_all_goes_on_past_a_refused_dataset(tmp_path: Path, monkeypatch):
    # a season one dataset refuses (too many failed games) must not skip the datasets after it
    from ncaa_wbb_data_build import cli
    from ncaa_wbb_data_build.build import SeasonFailedError

    first = next(iter(REGISTRY))
    built: list[str] = []

    def _fake(dataset, season, **kwargs):
        if dataset == first:
            raise SeasonFailedError(f"{dataset} {season}: simulated refusal")
        built.append(dataset)
        return pl.DataFrame()

    monkeypatch.setattr(cli, "build_season", _fake)
    rc = main(["build", "--dataset", "all", "--season", "2025", "--base", str(tmp_path), "--raw-root", RAW_ROOT])
    assert rc == 1
    assert built == [d for d in REGISTRY if d != first]

