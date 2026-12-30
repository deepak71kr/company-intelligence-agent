"""Checks that Chromium works on the host and reports the memory it needs."""

import asyncio
import logging
import time
from pathlib import Path

from app.sources.browser import open_browser

logger = logging.getLogger(__name__)

TEST_URL = "https://example.com/"
CACHE_SECONDS = 60
CGROUP = Path("/sys/fs/cgroup")

_lock = asyncio.Lock()
_cached: tuple[float, dict] | None = None


def _memory_mb(name: str) -> int | None:
    """Read a container memory figure. None when there is no limit or no container."""
    try:
        return round(int((CGROUP / name).read_text().strip()) / 1024**2)
    except (OSError, ValueError):
        return None


async def _open_test_page(timeout_seconds: float) -> dict:
    started = time.monotonic()
    result: dict = {"ok": False, "url": TEST_URL}
    try:
        async with asyncio.timeout(timeout_seconds):
            async with open_browser(timeout_seconds) as context:
                page = await context.new_page()
                await page.goto(TEST_URL, wait_until="domcontentloaded")
                result |= {"ok": True, "title": await page.title()}
    except Exception as error:  # the check must report a failure, not crash the app
        logger.exception("Browser check failed")
        result["error"] = type(error).__name__
    return result | {
        "seconds": round(time.monotonic() - started, 1),
        "memory_peak_mb": _memory_mb("memory.peak"),
        "memory_limit_mb": _memory_mb("memory.max"),
    }


async def check_browser(timeout_seconds: float) -> dict:
    """Run the check, reusing a recent result so the public endpoint can't be abused."""
    global _cached
    async with _lock:
        if _cached and time.monotonic() - _cached[0] < CACHE_SECONDS:
            return _cached[1] | {"cached": True}
        result = await _open_test_page(timeout_seconds)
        _cached = (time.monotonic(), result)
        return result | {"cached": False}
