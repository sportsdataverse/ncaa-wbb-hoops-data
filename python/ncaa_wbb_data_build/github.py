"""Bounded rate-limit handling for the shared GitHub credential."""

from __future__ import annotations

import json
import math
import re
import subprocess
import time

from ._logging import get_logger

log = get_logger()


class GhUnavailable(RuntimeError):
    """No authoritative answer. Never interpret this as an empty release."""


def _response(text: str) -> tuple[dict[str, str], str]:
    # gh api --include prints HTTP headers even on failed REST requests.
    if not text.startswith("HTTP/"):
        return {}, text
    head, _, body = text.replace("\r\n", "\n").partition("\n\n")
    return {
        k.lower(): v.strip()
        for k, v in (line.split(":", 1) for line in head.splitlines() if ":" in line)
    }, body


def _core() -> dict:
    proc = subprocess.run(
        ["gh", "api", "rate_limit", "--jq", ".resources.core"],
        text=True,
        capture_output=True,
        timeout=60,
    )
    if proc.returncode:
        raise GhUnavailable("could not check the GitHub core quota")
    return json.loads(proc.stdout)


def limited(error: str, headers: dict[str, str]) -> bool:
    return bool(
        re.search(
            r"HTTP(?:/\S+)?\s+429\b|rate limit exceeded|secondary rate limit|abuse detection",
            error,
            re.I,
        )
        or (
            "403" in error
            and (
                "retry-after" in headers or headers.get("x-ratelimit-remaining") == "0"
            )
        )
    )


class Quota:
    """One shared wait budget per invocation, including uploads and verification."""

    def __init__(self) -> None:
        self.seconds = 4200  # one hourly reset plus a bounded secondary cooldown

    def _wait(self, seconds: int) -> None:
        if seconds > self.seconds:
            raise GhUnavailable(
                "GitHub rate-limit wait budget exceeded; retry after reset"
            )
        self.seconds -= seconds
        log.warning("GitHub quota low or throttled, waiting %ds", seconds)
        time.sleep(seconds)

    def reserve(self, requests: int) -> None:
        # A snapshot, not a reservation. Other jobs can still exhaust the token.
        for attempt in range(4):
            core = _core()
            if core["remaining"] >= requests:
                return
            if attempt == 3:
                break
            self._wait(max(60, math.ceil(core["reset"] - time.time()) + 5))
        raise GhUnavailable("insufficient GitHub quota after reset")

    def cooldown(self, headers: dict[str, str], attempt: int) -> None:
        delay = int(headers.get("retry-after", 0))
        if headers.get("x-ratelimit-remaining") == "0" and headers.get(
            "x-ratelimit-reset"
        ):
            reset = int(headers.get("x-ratelimit-reset", 0))
        elif not delay and not int(headers.get("x-ratelimit-remaining", 0)):
            # gh release upload does not expose the HTTP response headers.
            core = _core()
            reset = core["reset"] if not core["remaining"] else 0
        else:
            reset = 0
        self._wait(max(delay, math.ceil(reset - time.time()) + 5, 60 * 2**attempt))

    def run(self, args: list[str], timeout: int = 180) -> str:
        """Retry throttling only. Leave permission errors and validation failures alone."""
        for attempt in range(4):
            cmd = ["gh", *args]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            headers, body = _response(proc.stdout or "")
            if not proc.returncode:
                return body
            error = proc.stderr or ""
            if not limited(error + "\n" + (proc.stdout or "")[:2000], headers):
                raise subprocess.CalledProcessError(proc.returncode, cmd, body, error)
            if attempt == 3:
                break
            self.cooldown(headers, attempt)
        raise GhUnavailable("GitHub still rate limited after three waits")
