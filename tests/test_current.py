"""Failure injection at the boundary of the current-season publisher."""

import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from ncaa_wbb_data_build import current, github
from ncaa_wbb_data_build.cli import main
from ncaa_wbb_data_build.publish import _sha256


def result(rc=0, out="", err=""):
    return subprocess.CompletedProcess([], rc, out, err)


@pytest.mark.parametrize(
    "error,header,wait",
    [
        (
            "HTTP 403: API rate limit exceeded",
            "X-RateLimit-Remaining: 0\r\nX-RateLimit-Reset: 1300",
            305,
        ),
        ("HTTP 429: Too Many Requests", "Retry-After: 125", 125),
        ("HTTP 403: secondary rate limit", "X-RateLimit-Remaining: 200", 60),
    ],
)
def test_rate_limited_metadata_waits_then_resumes(monkeypatch, error, header, wait):
    responses = iter(
        [
            result(1, f"HTTP/2.0 403 Forbidden\r\n{header}\r\n\r\n{{}}", error),
            result(
                out='HTTP/2.0 200 OK\n\n{"tag_name":"tag","draft":false,"prerelease":false,"assets":[]}'
            ),
        ]
    )
    sleeps = []
    monkeypatch.setattr(github.subprocess, "run", lambda *a, **k: next(responses))
    monkeypatch.setattr(github.time, "time", lambda: 1000)
    monkeypatch.setattr(github.time, "sleep", sleeps.append)
    assert current.Releases().listing("tag") == {}
    assert sleeps == [wait]


def test_shared_budget_bounded_and_no_auth_retries(monkeypatch):
    sleeps = []
    monkeypatch.setattr(github.time, "sleep", sleeps.append)
    monkeypatch.setattr(github.time, "time", lambda: 1000)
    monkeypatch.setattr(github, "_core", lambda: {"remaining": 1, "reset": 4600})
    quota = github.Quota()
    with pytest.raises(github.GhUnavailable, match="budget"):
        quota.reserve(40)
    assert sleeps == [3605]
    monkeypatch.setattr(
        github.subprocess,
        "run",
        lambda *a, **k: result(1, err="HTTP 403: Resource not accessible"),
    )
    with pytest.raises(subprocess.CalledProcessError):
        quota.run(["api", "example"])
    assert sleeps == [3605]


def test_upload_without_headers_waits_for_reset(monkeypatch, tmp_path):
    sleeps = []
    commands = []
    responses = iter(
        [
            result(1, err="gh: API rate limit exceeded for user"),
            result(out=json.dumps({"remaining": 0, "reset": 1500})),
            result(),
        ]
    )

    def run(cmd, **kw):
        commands.append(cmd)
        return next(responses)

    monkeypatch.setattr(github.subprocess, "run", run)
    monkeypatch.setattr(github.time, "time", lambda: 1000)
    monkeypatch.setattr(github.time, "sleep", sleeps.append)
    current.Releases().upload("tag", tmp_path / "example.sdv-next", "sha256:x")
    assert commands[0] == commands[2] and "--clobber" not in commands[0]
    assert commands[1][1:3] == ["api", "rate_limit"]
    assert sleeps == [505]


class Store:
    """Like GitHub, distinguish stable asset IDs from mutable, tag-local names."""

    def __init__(self):
        self.tags = {}
        self.serial = 0
        self.quota = self
        self.writes = []
        self.fail = None

    def reserve(self, n):
        assert n > 0

    def listing(self, tag):
        return deepcopy(self.tags[tag])

    def upload(self, tag, path, digest):
        assert path.name not in self.tags.setdefault(tag, {})
        self.serial += 1
        self.tags[tag][path.name] = {
            "id": self.serial,
            "digest": _sha256(path),
            "state": "uploaded",
        }
        self.writes.append(path.name)

    def locate(self, asset):
        return next(
            (r, n) for r in self.tags.values() for n, a in r.items() if a["id"] == asset
        )

    def rename(self, asset, name):
        r, old = self.locate(asset)
        assert name == old or name not in r
        r[name] = r.pop(old)
        self.writes.append(name)
        if self.fail == name:
            self.fail = None
            raise github.GhUnavailable("response lost after PATCH")

    def delete(self, asset):
        r, old = self.locate(asset)
        del r[old]
        self.writes.append(old)


@pytest.fixture
def batch(tmp_path, monkeypatch):
    monkeypatch.setattr(current.time, "sleep", lambda _: None)
    store = Store()
    files = {}
    for ds in ("pbp", "possessions"):
        tag = current.REGISTRY[ds].tag
        folder = tmp_path / tag
        folder.mkdir()
        files[tag] = []
        for ext in ("csv.gz", "rds", "parquet"):
            path = folder / f"{tag}_2027.{ext}"
            path.write_bytes(b"old")
            store.upload(tag, path, None)
            if ext != "csv.gz":
                path.write_bytes(b"new")
            files[tag].append(path)
    store.writes.clear()
    return files, store


def test_rollback_across_tags_and_resume_after_ambiguous_patch(batch):
    files, store = batch
    original = deepcopy(store.tags)
    store.fail = list(files.values())[1][1].name
    with pytest.raises(github.GhUnavailable, match="PATCH"):
        current.replace_batch(files, store)
    for tag, assets in original.items():
        for name, old in assets.items():
            assert old == store.tags[tag][name]
    assert not any("csv.gz" in name for name in store.writes)
    current.replace_batch(files, store)
    for tag, paths in files.items():
        for path in paths:
            assert store.tags[tag][path.name]["digest"] == _sha256(path)
        assert not any(".sdv-" in name for name in store.tags[tag])
    store.writes.clear()
    current.replace_batch(files, store)
    assert not store.writes


def test_corrupt_staging_never_moves_canonical_names(batch, monkeypatch):
    files, store = batch
    upload = store.upload

    def corrupt(tag, path, digest):
        upload(tag, path, digest)
        store.tags[tag][path.name]["digest"] = "sha256:wrong"

    monkeypatch.setattr(store, "upload", corrupt)
    with pytest.raises(github.GhUnavailable, match="unverified"):
        current.replace_batch(files, store)
    assert all(name.endswith(".sdv-next") for name in store.writes)


def test_partial_build_stops_before_upload_or_tree_change(tmp_path, monkeypatch):
    def missing(*args, **kw):
        class Empty:
            height = 0

        return Empty()

    monkeypatch.setattr(current, "build_season", missing)
    monkeypatch.setattr(current, "replace_batch", lambda *_: pytest.fail("published"))
    with pytest.raises(RuntimeError, match="incomplete"):
        main(
            [
                "build",
                "--dataset",
                "all",
                "--publish-current",
                "--season",
                "2027",
                "--base",
                str(tmp_path),
            ]
        )
    assert not list(tmp_path.iterdir())


def test_no_promotions_if_second_quota_check_fails(batch, monkeypatch):
    files, store = batch
    checks = iter([True, False])

    def reserve(n):
        if not next(checks):
            raise github.GhUnavailable("no quota for promotion")

    monkeypatch.setattr(store, "reserve", reserve)
    with pytest.raises(github.GhUnavailable, match="no quota"):
        current.replace_batch(files, store)
    assert store.writes and all(name.endswith(".sdv-next") for name in store.writes)


def test_matching_parquet_does_not_mask_stale_rds(batch):
    files, store = batch
    for tag, paths in files.items():
        pq = paths[-1]
        store.tags[tag][pq.name]["digest"] = _sha256(pq)
    current.replace_batch(files, store)
    assert not any(".parquet" in n for n in store.writes)
    assert all(paths[1].name in store.writes for paths in files.values())


def test_recover_interrupted_rename(batch):
    files, store = batch
    tag = next(iter(files))
    path = files[tag][1]
    store.rename(store.tags[tag][path.name]["id"], path.name + ".sdv-previous")
    current.replace_batch(files, store)
    assert store.tags[tag][path.name]["digest"] == _sha256(path)
    assert path.name + ".sdv-previous" not in store.tags[tag]


def test_rate_limit_on_promotion_waits_and_retries_same_id(monkeypatch):
    calls = []
    sleeps = []

    def run(cmd, **kw):
        calls.append(cmd)
        if len(calls) == 1:
            return result(
                1, "HTTP/2.0 429 Too Many Requests\nRetry-After: 90\n\n{}", "HTTP 429"
            )
        return result()

    monkeypatch.setattr(github.time, "sleep", sleeps.append)
    monkeypatch.setattr(github.subprocess, "run", run)
    current.Releases().rename(123, "file.parquet")
    assert sleeps == [1, 90]
    assert calls[0] == calls[1]
    assert calls[0][2].endswith("assets/123")
    assert calls[0][-3:] == ["PATCH", "-f", "name=file.parquet"]


def test_failed_rds_conversion_cannot_publish_partial_file(tmp_path, monkeypatch):
    from ncaa_wbb_data_build import rds

    def fail(parquet, dest):
        dest.write_bytes(b"truncated")
        raise RuntimeError("R failed while writing")

    monkeypatch.setattr(rds, "to_rds", fail)
    monkeypatch.setattr(current, "replace_batch", lambda *_: pytest.fail("published"))
    with pytest.raises(RuntimeError, match="R failed while writing"):
        current.publish_current(["team_ids"], 2027, tmp_path, str(tmp_path))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("existing", [True, False])
def test_local_install_reverses_completed_moves(tmp_path, monkeypatch, existing):
    stage = tmp_path / "stage"
    stage.mkdir()
    paths = [stage / "season.parquet", stage / "manifest.csv"]
    for path in paths:
        path.write_bytes(b"new")
    if existing:
        (tmp_path / paths[0].name).write_bytes(b"prior parquet")
    (tmp_path / paths[1].name).write_bytes(b"prior manifest")
    move = Path.replace

    def fail_second(self, target):
        if self == paths[1]:
            raise PermissionError("locked manifest")
        return move(self, target)

    monkeypatch.setattr(Path, "replace", fail_second)
    with pytest.raises(PermissionError, match="locked manifest"):
        current._install(paths, stage, tmp_path)
    assert (tmp_path / paths[1].name).read_bytes() == b"prior manifest"
    if existing:
        assert (tmp_path / paths[0].name).read_bytes() == b"prior parquet"
    else:
        assert not (tmp_path / paths[0].name).exists()
    assert not list(tmp_path.glob(".publish-rollback-*"))


@pytest.mark.parametrize("suffix", [None, ".sdv-next", ".sdv-previous"])
def test_metadata_only_recovery_preserves_matching_data(batch, suffix):
    files, store = batch
    current.replace_batch(files, store)
    tag = next(iter(files))
    name = "timestamp.json"
    asset = store.tags[tag][name]["id"]
    if suffix:
        store.rename(asset, name + suffix)
    else:
        store.delete(asset)
    store.writes.clear()
    current.replace_batch(files, store)
    assert store.tags[tag][name]["state"] == "uploaded"
    assert not any(".sdv-" in n for n in store.tags[tag])
    assert all(n.startswith("timestamp.") for n in store.writes)


@pytest.mark.parametrize("target", ["schedule.parquet", "schedule.rds.sdv-next"])
def test_lost_promotion_or_rollback_response_is_reconciled(monkeypatch, target):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if "PATCH" in cmd:
            return result(1, err="gh: HTTP 502")
        return result(out=json.dumps({"id": 42, "name": target, "state": "uploaded"}))

    monkeypatch.setattr(github.time, "sleep", lambda _: None)
    monkeypatch.setattr(github.subprocess, "run", run)
    current.Releases().rename(42, target)
    assert len(calls) == 2
    assert calls[0][2].endswith("assets/42")
    assert calls[1] == calls[0][:4]


@pytest.mark.parametrize("failure", ["timeout", "HTTP 503"])
def test_transient_patch_retries_only_after_readback(monkeypatch, failure):
    calls = []
    sleeps = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if len(calls) == 1:
            if failure == "timeout":
                raise subprocess.TimeoutExpired(cmd, 180)
            return result(1, err=failure)
        if "PATCH" in cmd:
            return result()
        return result(
            out=json.dumps(
                {"id": 42, "name": "schedule.rds.sdv-next", "state": "uploaded"}
            )
        )

    monkeypatch.setattr(github.time, "sleep", sleeps.append)
    monkeypatch.setattr(github.subprocess, "run", run)
    current.Releases().rename(42, "schedule.rds")
    assert calls == [calls[0], calls[0][:4], calls[0]]
    assert sleeps == [1, 5, 1]


@pytest.mark.parametrize(
    "error,attempts", [("HTTP 403", 1), ("HTTP 422", 1), ("HTTP 502", 3)]
)
def test_patch_failure_is_bounded_and_propagated(monkeypatch, error, attempts):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if "PATCH" in cmd:
            return result(1, err=error)
        return result(
            out=json.dumps({"id": 42, "name": "file.sdv-next", "state": "uploaded"})
        )

    monkeypatch.setattr(github.time, "sleep", lambda _: None)
    monkeypatch.setattr(github.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        current.Releases().rename(42, "file")
    assert len(calls) == attempts * 2


@pytest.mark.parametrize(
    "change", [{"id": 41}, {"name": "unrelated"}, {"state": "starter"}]
)
def test_ambiguous_patch_rejects_unexpected_readback(monkeypatch, change):
    responses = iter(
        [
            result(1, err="HTTP 502"),
            result(
                out=json.dumps(
                    {"id": 42, "name": "file", "state": "uploaded", **change}
                )
            ),
        ]
    )
    monkeypatch.setattr(github.time, "sleep", lambda _: None)
    monkeypatch.setattr(github.subprocess, "run", lambda *a, **kw: next(responses))
    with pytest.raises(RuntimeError, match="Unexpected asset metadata"):
        current.Releases().rename(42, "file")
