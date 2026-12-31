"""Opens public pages in a real Chromium browser.

Free hosts have little memory, so only one browser runs at a time and it is
closed as soon as the work is finished.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from playwright.async_api import BrowserContext, async_playwright

LOW_MEMORY_ARGS = [
    "--disable-dev-shm-usage",  # containers often have a tiny /dev/shm
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--renderer-process-limit=1",
]
# Stylesheets must load: some sites show nothing but "Loading..." without them.
SKIPPED_RESOURCES = {"image", "media", "font"}
# Trackers and chat widgets add nothing to read, but slow a small CPU down a lot.
SKIPPED_HOSTS = (
    "googletagmanager.com", "google-analytics.com", "doubleclick.net", "facebook.net",
    "hotjar.com", "clarity.ms", "segment.com", "intercom.io", "linkedin.com", "youtube.com",
    "cookielaw.org", "newrelic.com", "nr-data.net", "sentry.io", "hs-scripts.com",
)  # fmt: skip

_one_browser_at_a_time = asyncio.Semaphore(1)


async def _skip_heavy_files(route) -> None:
    host = urlsplit(route.request.url).hostname or ""
    if route.request.resource_type in SKIPPED_RESOURCES or host.endswith(SKIPPED_HOSTS):
        await route.abort()
    else:
        await route.continue_()


@asynccontextmanager
async def open_browser(timeout_seconds: float) -> AsyncIterator[BrowserContext]:
    async with _one_browser_at_a_time, async_playwright() as playwright:
        browser = await playwright.chromium.launch(args=LOW_MEMORY_ARGS)
        try:
            # Reduced motion stops counters that animate up from 0 being read halfway
            context = await browser.new_context(service_workers="block", reduced_motion="reduce")
            context.set_default_timeout(timeout_seconds * 1000)
            await context.route("**/*", _skip_heavy_files)
            yield context
        finally:
            await browser.close()
