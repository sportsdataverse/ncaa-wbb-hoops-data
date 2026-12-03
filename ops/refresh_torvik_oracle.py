"""Refresh ONE season of the Torvik league-RAPM oracle in ``ops/oracle/``.

The live season's Torvik ratings move every day, and gate 3 of
``ops/build_rapm_league.py`` joins the season to ``ops/oracle/ncaa_{lg}_torvik.parquet``.
This replaces that one season's rows with a fresh capture and leaves every other
season's rows untouched. ``scripts/cron_weekly_rapm_league.sh`` runs it before each
live-season build. Twin of the same file in ncaa-{mbb,wbb}-hoops-data; change both.

Ported from sportsdataverse-py ``dev/ncaa_rapm/build_oracle.py``, which built the
committed 2010-2026 history. The name crosswalk (exact first, then St./State and
NCAA-abbreviation variants against unclaimed Torvik teams, then the alias table) is
copied unchanged, so a season refreshed here matches one built there.

Source: the static per-year CSV (``https://barttorvik.com/<year>_team_results.csv``,
women's under ``/ncaaw/``). ``trank.php?csv=1`` answers HTTP 200 with HTML, so every
response is header-checked for ``adjoe`` before it is used.

Transport: Torvik answers HTTP 403 to the droplet's datacenter IP (2026-12-02), so the
fetch goes through a proxy when one is configured -- Decodo US residential first
(``DECODO_USER_NAME`` / ``DECODO_PASSWORD``, ports ``us.decodo.com:10001-10050``),
then ProxyBonanza (the ``PROXY_ENDPOINT`` / ``PROXY_KEY`` / ``PROXY_PKG`` pool, via
sdv-py's ``scrape.stats.proxy.load_proxies``), up to ``TRIES_PER_VENDOR`` proxies
each. ProxyBonanza's datacenter IPs got the same 403 on 2026-12-02; it stays as the
second vendor in case that changes. With neither configured it fetches directly,
which works from a residential network. Credentials are read from the environment
and never printed; a failure names only the vendor and the proxy host and port.

Refuses to write (exit 1) when the fetch fails or is not CSV, when fewer than
``MIN_MATCHED`` teams cross-walk (gate 3 needs 250 joined), or when a matched row has
a null efficiency.

    python ops/refresh_torvik_oracle.py --league mbb --season 2027
    python ops/refresh_torvik_oracle.py --league mbb --season 2027 --csv saved.csv   # offline
"""

from __future__ import annotations

import argparse
import os
import random
import re
import sys
import unicodedata
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

import polars as pl

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
_BASE = {
    "mbb": "https://barttorvik.com/{year}_team_results.csv",
    "wbb": "https://barttorvik.com/ncaaw/{year}_team_results.csv",
}
#: Gate 3 needs >= 250 joined teams; a crosswalk below this is a broken capture.
MIN_MATCHED = 250
SCHEMA = {
    "season": pl.Utf8,
    "team": pl.Utf8,
    "torvik_team": pl.Utf8,
    "adjoe": pl.Float64,
    "adjde": pl.Float64,
    "barthag": pl.Float64,
    "adjem": pl.Float64,
}

#: NCAA's period-abbreviations, expanded token-wise before normalization.
_ABBR = {
    "ark": "arkansas",
    "ky": "kentucky",
    "mich": "michigan",
    "ill": "illinois",
    "caro": "carolina",
    "tenn": "tennessee",
    "fla": "florida",
    "ga": "georgia",
    "ala": "alabama",
    "ariz": "arizona",
    "colo": "colorado",
    "ind": "indiana",
    "mo": "missouri",
    "la": "louisiana",
    "val": "valley",
    "so": "southern",
    "wash": "washington",
    "conn": "connecticut",
    "miss": "mississippi",
    "tex": "texas",
    "col": "college",
    "u": "university",
    "st": "state",
    "mont": "montana",
    "neb": "nebraska",
}

#: Pure acronyms and irregulars, seeded from the first run's unmatched report.
_ALIAS = {
    "csun": "cal st. northridge",
    "etsu": "east tennessee st.",
    "fgcu": "florida gulf coast",
    "iupui": "iu indy",
    "niu": "northern illinois",
    "sfa": "stephen f. austin",
    "siue": "siu edwardsville",
    "uic": "illinois chicago",
    "uiw": "incarnate word",
    "ulm": "louisiana monroe",
    "umes": "maryland eastern shore",
    "uncw": "unc wilmington",
    "uni": "northern iowa",
    "utrgv": "ut rio grande valley",
    "uconn": "connecticut",
    "ualbany": "albany",
    "olemiss": "mississippi",
    "omaha": "nebraska omaha",
    "kansascity": "umkc",
    "southerncalifornia": "usc",
    "seattleu": "seattle",
    "lmuca": "loyola marymount",
    "armywestpoint": "army",
    "bostonu": "boston university",
    "californiabaptist": "cal baptist",
    "queensnc": "queens",
    "stthomasmn": "st. thomas",
    "prairieview": "prairie view a and m",
    "lamaruniversity": "lamar",
    "loyolamaryland": "loyola md",
    "colofcharleston": "charleston",
    "appstate": "appalachian st.",
}


def read_torvik(text: str) -> pl.DataFrame:
    """Parse a Torvik CSV, de-duplicating its header (it repeats ``rank``)."""
    lines = text.splitlines()
    cols, seen = [], {}
    for raw in lines[0].split(","):
        name = raw.strip() or "col"
        seen[name] = seen.get(name, 0) + 1
        cols.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    body = "\n".join(lines[1:]).encode("utf-8")
    return pl.read_csv(body, has_header=False, new_columns=cols)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s.lower().replace("&", " and "))


def _expand(name: str) -> str:
    toks = re.split(r"[\s\-\.]+", re.sub(r"[^A-Za-z0-9\s\-\.]", " ", name).strip())
    return " ".join(_ABBR.get(t.lower(), t) for t in toks if t)


def variants(name: str) -> "set[str]":
    out = {norm(name), norm(_expand(name))}
    for base in list(out):
        if base.endswith("state"):
            out |= {base[:-5] + "st", base[:-5]}
        elif base.endswith("st"):
            out |= {base[:-2] + "state", base[:-2]}
        else:
            out |= {base + "st", base + "state"}
    alias = _ALIAS.get(norm(name))
    if alias:
        out |= {norm(alias), norm(_expand(alias))}
    return {v for v in out if v}


def crosswalk(torvik_teams: "list[str]", ncaa_teams: "list[str]") -> "dict[str, str]":
    """NCAA name -> Torvik name. Greedy, claim-consuming, exact-first."""
    by_norm: "dict[str, list[str]]" = {}
    for t in torvik_teams:
        by_norm.setdefault(norm(t), []).append(t)

    pair: "dict[str, str]" = {}
    used: "set[str]" = set()
    for n in ncaa_teams:
        c = by_norm.get(norm(n))
        if c and len(c) == 1 and c[0] not in used:
            pair[n] = c[0]
            used.add(c[0])

    for _ in range(3):  # iterate to a fixpoint; each pass only sees unclaimed
        idx: "dict[str, set[str]]" = {}
        for t in (x for x in torvik_teams if x not in used):
            for v in variants(t):
                idx.setdefault(v, set()).add(t)
        progressed = 0
        for n in [x for x in ncaa_teams if x not in pair]:
            hits: "set[str]" = set()
            for v in variants(n):
                hits |= {h for h in idx.get(v, set()) if h not in used}
            if len(hits) == 1:
                h = hits.pop()
                pair[n] = h
                used.add(h)
                progressed += 1
        if not progressed:
            break
    return pair


#: Proxies tried per vendor before moving on (one GET each).
TRIES_PER_VENDOR = 3
_DECODO_PORTS = range(10001, 10051)


def _bonanza_proxies() -> "list[str]":
    """ProxyBonanza pool URLs, or [] when PROXY_* is unset or the pool is unreachable."""
    if not all(os.environ.get(v) for v in ("PROXY_ENDPOINT", "PROXY_KEY", "PROXY_PKG")):
        return []
    try:
        from sportsdataverse.scrape.stats.proxy import load_proxies

        pool = load_proxies()
    except Exception as exc:  # noqa: BLE001 - a malformed vendor reply must not end the run
        print(f"  proxybonanza: pool load failed ({type(exc).__name__})", flush=True)
        return []
    return [
        f"http://{quote(str(p['login']), safe='')}:{quote(str(p['password']), safe='')}@{p['ip']}:{p['port']}"
        for p in pool
    ]


def _decodo_proxies() -> "list[str]":
    """Decodo US residential port URLs, or [] when DECODO_* is unset."""
    user, pw = os.environ.get("DECODO_USER_NAME"), os.environ.get("DECODO_PASSWORD")
    if not user or not pw:
        return []
    return [
        f"http://{quote(user, safe='')}:{quote(pw, safe='')}@us.decodo.com:{port}"
        for port in _DECODO_PORTS
    ]


def _hostport(proxy: str) -> str:
    parts = urlsplit(proxy)
    return f"{parts.hostname}:{parts.port}"


def _get(url: str, proxy: "str | None") -> str:
    handlers = (
        [urllib.request.ProxyHandler({"http": proxy, "https": proxy})] if proxy else []
    )
    with urllib.request.build_opener(*handlers).open(url, timeout=60) as r:  # noqa: S310 - fixed https host
        body = r.read()
    text = body.decode("utf-8", "replace")
    if "adjoe" not in text[:200]:
        raise RuntimeError(f"not CSV ({len(body)} bytes)")
    return text


#: (name, credential env vars, pool builder), in the order they are tried.
_VENDORS = (
    ("decodo", ("DECODO_USER_NAME", "DECODO_PASSWORD"), _decodo_proxies),
    ("proxybonanza", ("PROXY_ENDPOINT", "PROXY_KEY", "PROXY_PKG"), _bonanza_proxies),
)


def _status(exc: Exception) -> "int | None":
    """HTTP status of a failed attempt, including a proxy's CONNECT refusal (e.g. 407).

    A refused CONNECT surfaces as a URLError whose reason reads "Tunnel connection
    failed: 407 ..."; only the 3-digit code is kept, never the message.
    """
    code = getattr(exc, "code", None)
    if code:
        return int(code)
    m = re.search(r"Tunnel connection failed: (\d{3})", str(getattr(exc, "reason", "")))
    return int(m.group(1)) if m else None


def fetch(league: str, season: int) -> str:
    """Download one season's CSV through the first proxy that returns real CSV.

    Pools are built one vendor at a time, so a vendor whose pool fails to load never
    stops the next one. Only a run with no proxy credentials at all fetches directly.
    """
    url = _BASE[league].format(year=season)
    configured = [v for v in _VENDORS if all(os.environ.get(k) for k in v[1])]
    if not configured:
        print("  no proxy credentials set: fetching directly", flush=True)
        return _get(url, None)  # a residential run
    errors = []
    for name, _env, build in configured:
        pool = build()
        if not pool:
            print(f"  {name}: no proxies in the pool", flush=True)
            errors.append(f"{name}: empty pool")
            continue
        for proxy in random.sample(pool, min(TRIES_PER_VENDOR, len(pool))):
            try:
                text = _get(url, proxy)
            except Exception as exc:  # noqa: BLE001 - try the next proxy
                # str(exc) can embed the proxy URL; log only the class and status.
                status = _status(exc)
                err = f"{name} {_hostport(proxy)}: {type(exc).__name__}{f' {status}' if status else ''}"
                print(f"  failed via {err}", flush=True)
                errors.append(err)
                continue
            print(f"  fetched via {name} {_hostport(proxy)}", flush=True)
            return text
    raise RuntimeError(f"{url}: every proxy failed -- " + "; ".join(errors))


def ncaa_teams(league: str, season: int) -> "list[str]":
    f = (
        _REPO
        / league
        / "team_rosters"
        / "parquet"
        / f"ncaa_{league}_team_rosters_{season}.parquet"
    )
    if not f.is_file():
        raise RuntimeError(f"no team_rosters for {season}: {f}")
    return sorted(set(pl.read_parquet(f)["team"].to_list()))


def season_rows(league: str, season: int, text: str) -> pl.DataFrame:
    t = read_torvik(text)
    nc = ncaa_teams(league, season)
    pair = crosswalk(list(t["team"]), nc)
    tv = {r["team"]: r for r in t.iter_rows(named=True)}
    rows, nulls = [], 0
    for n, tname in pair.items():
        src = tv[tname]
        if src.get("adjoe") is None or src.get("adjde") is None:
            nulls += 1
            continue
        rows.append(
            {
                "season": str(season),
                "team": n,
                "torvik_team": tname,
                "adjoe": float(src["adjoe"]),
                "adjde": float(src["adjde"]),
                "barthag": float(src["barthag"])
                if src.get("barthag") is not None
                else None,
                "adjem": float(src["adjoe"]) - float(src["adjde"]),
            }
        )
    print(
        f"  {league} {season}: torvik={t.height} ncaa={len(nc)} matched={len(pair)} "
        f"({100 * len(pair) / len(nc):.1f}%) null_eff={nulls}",
        flush=True,
    )
    if nulls:
        raise RuntimeError(f"{nulls} matched team(s) have a null adjoe/adjde")
    if len(rows) < MIN_MATCHED:
        raise RuntimeError(f"only {len(rows)} teams matched (< {MIN_MATCHED})")
    return pl.DataFrame(rows, schema=SCHEMA)


def main(argv: "list[str] | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--league", choices=sorted(_BASE), required=True)
    ap.add_argument(
        "--season", type=int, required=True, help="END year (2027 = 2026-27)"
    )
    ap.add_argument(
        "--csv", default=None, help="read this saved CSV instead of fetching"
    )
    ap.add_argument("--dry-run", action="store_true", help="report, write nothing")
    a = ap.parse_args(argv)

    dest = _HERE / "oracle" / f"ncaa_{a.league}_torvik.parquet"
    try:
        text = (
            Path(a.csv).read_text(encoding="utf-8", errors="replace")
            if a.csv
            else fetch(a.league, a.season)
        )
        new = season_rows(a.league, a.season, text)
    except Exception as exc:  # noqa: BLE001 - one line, then a non-zero exit
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1

    old = pl.read_parquet(dest)
    assert old.schema == new.schema, (
        f"oracle schema drift: {old.schema} vs {new.schema}"
    )
    kept = old.filter(pl.col("season") != str(a.season))
    out = pl.concat([kept, new]).sort(["season", "team"])
    replaced = old.height - kept.height
    print(
        f"  {dest.name}: {old.height} -> {out.height} rows "
        f"(season {a.season}: {replaced} replaced by {new.height})",
        flush=True,
    )
    if a.dry_run:
        print("  dry run: not written")
        return 0
    out.write_parquet(dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
