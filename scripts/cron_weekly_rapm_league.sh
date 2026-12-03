#!/usr/bin/env bash
# Droplet cron entry: weekly in-season refresh of league-wide RAPM (ncaa_wbb_rapm tag).
# Twin of ncaa-mbb-hoops-data/scripts/cron_weekly_rapm_league.sh; change both together.
#
#   1. Refresh the live season's Torvik rows in ops/oracle/ (ops/refresh_torvik_oracle.py)
#      and commit the oracle if it moved, so every publish's external gate is on record.
#   2. Build the live season (ops/build_rapm_league.py, every frozen gate).
#   3. Passed -> publish it (ops/publish_rapm_league.py --publish, which re-validates).
#      Failed a gate -> HELD: nothing is published and the run exits 0. Early in the
#      season the 3-season pool is thin and a gate is expected to fail; floors are frozen
#      and never lowered here. Anything else (fetch, crash, push) exits 1 -> cron_alert.
#
# Torvik is fetched once per run (one static CSV). It answers 403 to the droplet's
# datacenter IP, so the fetch goes through Decodo, then ProxyBonanza (credentials lifted
# from ~/.Renviron below, never echoed). The build reads only the committed data trees,
# never stats.ncaa.org.
#
# Cron (droplet, ET): 30 16 * 1-4,11-12 1 -- Monday afternoon, after the 07:50
# cron_publish_current.sh run, 30 minutes after the mbb twin.
#   bash scripts/cron_weekly_rapm_league.sh [YYYY]     # END year, default from the date
#   watch: tail -f logs/cron_weekly_rapm_league_$(date -u +%Y%m%d).log
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export PATH="/root/.local/bin:${PATH}"   # cron PATH lacks uv
LG=wbb
M=$((10#$(date +%m))); SEASON=$(date +%Y); [ "$M" -ge 8 ] && SEASON=$((SEASON + 1))
SEASON="${1:-$SEASON}"
echo "=== cron_weekly_rapm_league ${LG} ${SEASON} $(date -u +%FT%TZ)"
fail() { echo "::error ::$*"; echo "EXIT=1"; exit 1; }

# Proxy credentials live in ~/.Renviron, which only R loads -- lift them here (the same
# block as hoopR-nba-stats-data's nightly scripts). Never echoed. An already-set value wins.
for f in "${HOME}/.Renviron" "${HOME}/Documents/.Renviron"; do
  [ -f "${f}" ] || continue
  for v in PROXY_ENDPOINT PROXY_KEY PROXY_PKG DECODO_USER_NAME DECODO_PASSWORD; do
    if [ -z "${!v:-}" ]; then
      val="$(sed -nE "s/^[[:space:]]*${v}[[:space:]]*=[[:space:]]*//p" "${f}" \
             | head -1 | tr -d '\r' | sed -E 's/[[:space:]]+$//')"
      # Strip one matching pair of outer quotes, as R does; quotes inside the value stay.
      case "${val}" in
        \"*\" | \'*\') val="${val:1:${#val}-2}" ;;
      esac
      [ -n "${val}" ] && export "${v}=${val}"
    fi
  done
done

# Hold the git_pull sweep's lock for the whole run, as cron_publish_current.sh does: the
# sweep would autostash the oracle edit, and the build should not see the tree move.
# git children get 9>&- so a daemonized gc / credential cache cannot keep the lock.
exec 9>/tmp/git_pull_sdv.lock
flock -w 3600 9 || fail "git_pull sweep held its lock for 1h"
branch=$(git rev-parse --abbrev-ref HEAD)
if [ "$branch" != main ] || [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  git status --short --untracked-files=no | head -20
  fail "checkout is on '$branch' or has tracked changes; refusing to run"
fi
export PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8

push_main() {
  for attempt in 1 2 3; do   # rebase --merge: parquet blobs hang the am backend
    git push -q origin HEAD 9>&- && return 0
    git fetch -q origin main 9>&- && git rebase -q --merge origin/main 9>&- \
      || { git rebase --abort 2>/dev/null; return 1; }
  done
  return 1
}

# Sync with origin. An earlier run whose oracle push failed leaves its commit on local
# main, and a plain `pull --ff-only` would then refuse on every later run once origin
# moves. Replay and push those commits first -- but only this job's own: anything else
# ahead of origin is not ours to push.
git fetch -q origin main 9>&- || fail "git fetch failed"
ahead=$(git log --format=%s origin/main..HEAD)
if [ -n "$ahead" ]; then
  if printf '%s\n' "$ahead" | grep -qv '^chore(ops): Torvik oracle for '; then
    printf '%s\n' "$ahead"
    fail "local main has commits ahead of origin that are not this job's oracle commits"
  fi
  git rebase -q --merge origin/main 9>&- \
    || { git rebase --abort 2>/dev/null; fail "cannot replay a retained oracle commit"; }
  push_main || fail "retained oracle commit still cannot be pushed"
  echo "pushed $(printf '%s\n' "$ahead" | wc -l) retained oracle commit(s)"
else
  git merge -q --ff-only origin/main 9>&- || fail "fast-forward to origin/main failed"
fi

# Pre-season (November, before the new season's rosters land): nothing to build yet.
ROSTERS="${LG}/team_rosters/parquet/ncaa_${LG}_team_rosters_${SEASON}.parquet"
[ -f "$ROSTERS" ] || { echo "HELD: no ${ROSTERS} yet; nothing to build"; echo "EXIT=0"; exit 0; }

# 1. Oracle
ORACLE="ops/oracle/ncaa_${LG}_torvik.parquet"
uv run --quiet python ops/refresh_torvik_oracle.py --league "$LG" --season "$SEASON" 9>&- \
  || fail "Torvik oracle refresh failed (fetch, CSV check or crosswalk floor)"
if git diff --quiet -- "$ORACLE"; then
  echo "oracle unchanged"
else
  git add -- "$ORACLE"
  git -c user.name="Github Action" -c user.email="action@github.com" \
    commit -q -m "chore(ops): Torvik oracle for ${SEASON}, as of $(date -u +%F) [skip ci]" 9>&- \
    || fail "oracle commit failed"
  push_main || fail "oracle push failed"
  echo "oracle committed $(git rev-parse --short HEAD)"
fi

# 2. Build, in a fresh dir: the publisher uploads every *_rapm_league_*.parquet it finds.
OUT="$(mktemp -d "/tmp/rapm_league_${LG}_${SEASON}.XXXXXX")"
trap 'rm -rf "${OUT}"' EXIT
uv run --quiet python ops/build_rapm_league.py --league "$LG" --season "$SEASON" --out "$OUT" 9>&- \
  2>&1 | tee "$OUT/build.log"
brc=${PIPESTATUS[0]}

# 3. Publish, hold, or fail
if [ "$brc" -eq 0 ] && [ -f "$OUT/ncaa_${LG}_rapm_league_${SEASON}.parquet" ]; then
  uv run --quiet python ops/publish_rapm_league.py --league "$LG" --rapm-dir "$OUT" --publish 9>&- \
    || fail "publish failed"
  echo "published ncaa_${LG}_rapm_${SEASON}"
  echo "EXIT=0"; exit 0
fi
if [ "$brc" -eq 1 ] && grep -q "GATE FAIL" "$OUT/build.log"; then   # gates reject with rc 1
  echo "HELD: ${SEASON} failed a frozen gate ($(grep -m1 'GATE FAIL' "$OUT/build.log" | sed 's/^ *//')); nothing published"
  echo "EXIT=0"; exit 0
fi
fail "build exited ${brc} without a gate verdict"
