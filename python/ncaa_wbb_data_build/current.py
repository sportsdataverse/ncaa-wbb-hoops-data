"""Stage a current-season run before replacing any public asset.

GitHub has no multi-asset transaction. Upload to non-consumer names first,
then swap by asset ID, retaining the old IDs until the entire batch verifies.
The production cron lock serializes publishers across the two leagues.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from sportsdataverse.release import write_release_sidecars

from ._logging import get_logger
from .build import build_season
from .config import PKG_FUNCTION, REGISTRY
from .github import GhUnavailable, Quota
from .io import manifest_path
from .publish import (
    _GH_UPLOAD_TIMEOUT,
    DEFAULT_REPO,
    _dataset_files,
    _is_transient,
    _sha256,
)

log = get_logger()
_NEXT = ".sdv-next"
_OLD = ".sdv-previous"


def _public_name(name: str) -> str:
    return name.removesuffix(_NEXT).removesuffix(_OLD)


class Releases:
    def __init__(self, repo: str = DEFAULT_REPO) -> None:
        self.repo = repo
        self.quota = Quota()

    def _api(self, path: str, *args: str) -> str:
        return self.quota.run(
            ["api", f"repos/{self.repo}/releases/{path}", "--include", *args]
        )

    def _read(self, path: str) -> dict:
        for attempt in range(3):
            try:
                data = json.loads(self._api(path))
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                if attempt == 2 or (
                    isinstance(exc, subprocess.CalledProcessError)
                    and not _is_transient(exc.stderr or "")
                ):
                    raise
                time.sleep(5 * (attempt + 1))
        return data

    def listing(self, tag: str) -> dict[str, dict]:
        # Current-season tags already exist. Even a 404 must stop this run.
        release = self._read(f"tags/{tag}")
        if release["tag_name"] != tag or release["draft"] or release["prerelease"]:
            raise GhUnavailable(f"{tag}: expected a published release")
        return {asset["name"]: asset for asset in release["assets"]}

    def rename(self, asset: int, name: str) -> None:
        # PATCH can commit even when gh exits nonzero. This also applies
        # to rollback. Never infer success from the destination name alone.
        path = f"assets/{asset}"
        for attempt in range(3):
            time.sleep(1)
            try:
                self._api(path, "-X", "PATCH", "-f", f"name={name}")
                return
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                # Log only a status code, never headers, URLs or response bodies.
                timeout = isinstance(exc, subprocess.TimeoutExpired)
                error = "" if timeout else exc.stderr or ""
                status = re.search(r"HTTP(?:/\S+)?\s+(\d{3})\b", error)
                reason = "timeout" if timeout else "gh error"
                if status:
                    reason = "HTTP " + status[1]
                log.warning("Checking asset %d after PATCH %s", asset, reason)
                remote = self._read(path)
                if (
                    remote["id"] != asset
                    or remote["state"] != "uploaded"
                    or _public_name(remote["name"]) != _public_name(name)
                ):
                    raise RuntimeError(
                        f"Unexpected asset metadata for {asset}"
                    ) from exc
                if remote["name"] == name:
                    log.info("Confirmed rename of asset %d to %s", asset, name)
                    return
                if attempt == 2 or not (timeout or _is_transient(error + " " + reason)):
                    raise
                time.sleep(5 * (attempt + 1))

    def delete(self, asset: int) -> None:
        time.sleep(1)
        self._api(f"assets/{asset}", "-X", "DELETE")

    def upload(self, tag: str, path: Path, digest: str) -> None:
        # No --clobber. If a response was lost, inspect the pending asset before retrying.
        for attempt in range(3):
            try:
                self.quota.run(
                    ["release", "upload", tag, str(path), "--repo", self.repo],
                    timeout=_GH_UPLOAD_TIMEOUT,
                )
                return
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                pending = self.listing(tag).get(path.name)
                if _matches(pending, digest):
                    return
                if isinstance(exc, subprocess.CalledProcessError) and not _is_transient(
                    exc.stderr or ""
                ):
                    raise
                if attempt == 2:
                    raise
                if pending:
                    self.delete(pending["id"])
                time.sleep(5 * (attempt + 1))


def _matches(asset: dict | None, digest: str) -> bool:
    return bool(asset and asset["state"] == "uploaded" and asset["digest"] == digest)


def replace_batch(files: dict[str, list[Path]], api: Releases) -> None:
    """Prepare every tag, verify pending bytes, promote data before sidecars, then verify again."""
    original = {tag: api.listing(tag) for tag in files}
    expected: dict[tuple[str, str], str] = {}
    changes: dict[tuple[str, str], Path] = {}
    for tag, paths in files.items():
        remote = original[tag]
        for path in paths:
            key = tag, path.name
            expected[key] = _sha256(path)
            if not _matches(remote.get(path.name), expected[key]):
                changes[key] = path
        # An interrupted first publication may leave only a metadata backup.
        # A healthy no-op must not advance the public timestamps.
        sidecars = write_release_sidecars(paths[0].parent, PKG_FUNCTION.get(tag))
        if any(
            (tag, p.name) in changes or p.name + _OLD in remote for p in paths
        ) or any(
            remote.get(p.name, {}).get("state") != "uploaded"
            or not remote[p.name].get("digest")
            or p.name + _OLD in remote
            or p.name + _NEXT in remote
            for p in sidecars
        ):
            for path in sidecars:
                key = tag, path.name
                expected[key] = _sha256(path)
                if not _matches(remote.get(path.name), expected[key]):
                    changes[key] = path

    # A retry can generate identical bytes in the same second. Still verify
    # and clean reserved names, even when there is no file to promote.
    if not changes and not any(
        name + suffix in original[tag]
        for tag, name in expected
        for suffix in (_OLD, _NEXT)
    ):
        log.info("All %d assets match GitHub", len(expected))
        return

    log.info("Preparing %d changed assets across %d tags", len(changes), len(files))
    prepared = _prepare(api, original, changes, expected)
    _promote(api, prepared, changes, expected)


def _prepare(api: Releases, original: dict, changes: dict, expected: dict) -> dict:
    """No canonical names move until every staged digest has been checked."""
    # Allow for CLI lookups, upload, promotion, verification, cleanup and rollback.
    api.quota.reserve(10 * len(changes) + 3 * len(original) + 50)
    for (tag, name), path in changes.items():
        pending = original[tag].get(name + _NEXT)
        if _matches(pending, expected[tag, name]):
            continue
        if pending:
            api.delete(pending["id"])
        staged = path.with_name(name + _NEXT)
        shutil.copyfile(path, staged)
        time.sleep(1)
        api.upload(tag, staged, expected[tag, name])

    api.quota.reserve(5 * len(changes) + 2 * len(original) + 50)
    prepared = {tag: api.listing(tag) for tag in original}
    for (tag, name), digest in expected.items():
        target = name + _NEXT if (tag, name) in changes else name
        if not _matches(prepared[tag].get(target), digest):
            raise GhUnavailable(f"{tag}: unverified staged asset {target}")
        # Download counts can change while a reader fetches a file.
        if any(
            prepared[tag].get(name, {}).get(field)
            != original[tag].get(name, {}).get(field)
            for field in ("id", "digest", "state")
        ):
            raise GhUnavailable(f"{tag}: {name} changed during staging")

    return prepared


def _promote(api: Releases, prepared: dict, changes: dict, expected: dict) -> None:
    undo: list[tuple[int, str]] = []
    backups = [
        prepared[tag][name + suffix]["id"]
        for tag, name in expected
        for suffix in (_OLD, _NEXT)
        if (tag, name) not in changes and name + suffix in prepared[tag]
    ]
    try:
        # All data first, then loader metadata and timestamps. No slow uploads in this window.
        for tag, name in sorted(
            changes, key=lambda k: k[1].startswith(("timestamp.", "package_function."))
        ):
            remote = prepared[tag]
            previous = remote.get(name + _OLD)
            if previous:
                # A killed run left a backup. Keep it if the canonical name is missing.
                if name in remote:
                    api.delete(previous["id"])
                else:
                    backups.append(previous["id"])
                    undo.append((previous["id"], name))
            if name in remote:
                old = remote[name]["id"]
                undo.append((old, name))
                api.rename(old, name + _OLD)
                backups.append(old)
            new = remote[name + _NEXT]["id"]
            undo.append((new, name + _NEXT))
            api.rename(new, name)

        for tag in prepared:
            remote = api.listing(tag)
            for (t, name), digest in expected.items():
                if t == tag and not _matches(remote.get(name), digest):
                    raise GhUnavailable(f"{tag}: published digest mismatch for {name}")
    except Exception:
        # Include the in-flight rename: a timeout can follow a successful PATCH.
        # Restore in reverse order. Do not keep sending writes into a blocked API.
        for asset, name in reversed(undo):
            try:
                api.rename(asset, name)
            except GhUnavailable:
                log.error(
                    "ROLLBACK INCOMPLETE: quota still blocked. Retained .sdv-previous backups; rerun the batch after reset."
                )
                break
            except Exception:
                log.exception(
                    "ROLLBACK INCOMPLETE: restore asset %d to %s", asset, name
                )
        raise

    log.info("Verified %d assets across %d tags", len(expected), len(prepared))
    for asset in backups:
        try:
            api.delete(asset)
        except GhUnavailable:
            log.warning(
                "Quota unavailable during backup cleanup. Retained backups starting at %d",
                asset,
            )
            break
        except Exception:
            log.warning("Verified release retained backup asset %d", asset)


def _install(outputs: list[Path], stage: Path, base: Path) -> None:
    """Undo partial local installs. Preserve backups outside staging if rollback fails."""
    backup = Path(mkdtemp(dir=base, prefix=".publish-rollback-"))
    installed: list[tuple[Path, Path | None]] = []
    keep = False
    try:
        for src in outputs:
            rel = src.relative_to(stage)
            dest = base / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            saved = None
            if dest.exists():
                saved = backup / rel
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, saved)
            src.replace(dest)
            installed.append((dest, saved))
    except BaseException:
        for dest, saved in reversed(installed):
            try:
                if saved is None:
                    dest.unlink(missing_ok=True)
                else:
                    saved.replace(dest)
            except OSError:
                keep = True
                log.exception(
                    "LOCAL ROLLBACK INCOMPLETE for %s; inspect %s", dest, backup
                )
        raise
    finally:
        if not keep:
            shutil.rmtree(backup, ignore_errors=True)


def publish_current(
    datasets: list[str], season: int, base: Path, raw_root: str | None
) -> int:
    """Build in a fresh directory. A failed run leaves the tracked producer tree clean."""
    base.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=base, prefix=".publish-") as tmp:
        stage = Path(tmp)
        files = {}
        outputs = []
        for dataset in datasets:
            spec = REGISTRY[dataset]
            manifest = manifest_path(spec, base)
            staged_manifest = manifest_path(spec, stage)
            if manifest.exists():
                staged_manifest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(manifest, staged_manifest)
            df = build_season(
                dataset, season, base=stage, raw_root=raw_root, stage_only=True
            )
            paths = _dataset_files(spec, season, stage)
            if (
                not df.height
                or len(paths) != 3
                or not all(p.stat().st_size for p in paths)
            ):
                raise RuntimeError(
                    f"{dataset} {season}: incomplete current-season build"
                )
            del df
            files[spec.tag] = sorted(paths, key=lambda p: p.suffix == ".parquet")
            outputs.extend([*paths, staged_manifest])

        replace_batch(files, Releases())
        _install(outputs, stage, base)
    return 0
