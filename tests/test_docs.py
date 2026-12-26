"""The dataset pages: every column is described and the committed files are current."""

from __future__ import annotations

import re

from ncaa_wbb_data_build import docs
from ncaa_wbb_data_build.config import REGISTRY
from ncaa_wbb_data_build.schemas import SCHEMAS


def test_every_dataset_has_a_page_a_schema_and_descriptions():
    assert list(docs.PAGES) == list(SCHEMAS) == list(REGISTRY)
    assert set(docs._store()) == {"shared", *REGISTRY}


def test_every_column_is_described():
    missing = [f"{d}.{c}" for d, cols in SCHEMAS.items() for c in cols if not docs.describe(d, c).strip()]
    assert not missing


def test_no_description_is_left_over():
    store = docs._store()
    used = {c for cols in SCHEMAS.values() for c in cols}
    left = [f"shared.{c}" for c in store["shared"] if c not in used]
    left += [f"{d}.{c}" for d in REGISTRY for c in store[d] if c not in SCHEMAS[d]]
    assert not left


def test_descriptions_say_more_than_the_column_name():
    """Placeholders like "Home." for ``home`` got into sdv-py's own docs."""

    def words(text: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()

    echoes = [f"{d}.{c}" for d, cols in SCHEMAS.items() for c in cols if words(docs.describe(d, c)) == words(c)]
    assert not echoes


def test_generated_files_are_current(capsys):
    assert docs.main(["--check"]) == 0, capsys.readouterr().out


def test_check_reports_a_stale_page(tmp_path, monkeypatch, capsys):
    stale = tmp_path / "pbp.md"
    stale.write_text("old", encoding="utf-8")
    monkeypatch.setattr(docs, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(docs, "outputs", lambda: {stale: "new"})
    assert docs.main(["--check"]) == 1
    assert "pbp.md is stale" in capsys.readouterr().out
    assert stale.read_text(encoding="utf-8") == "old"
