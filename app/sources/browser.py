"""Opens public pages in a real Chromium browser.

Free hosts have little memory, so only one browser runs at a time and it is
closed as soon as the work is finished.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from playwright.async_api import BrowserContext, async_playwright

LOW_MEMORY_ARGS = [
    "--disable-dev-shm-usage",  # containers often have a tiny /dev/shm
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--renderer-process-limit=1",
]
SKIPPED_RESOURCES = {"image", "media", "font"}

_one_browser_at_a_time = asyncio.Semaphore(1)


async def _skip_heavy_files(route) -> None:
    if route.request.resource_type in SKIPPED_RESOURCES:
        await route.abort()
    else:
        await route.continue_()


@asynccontextmanager
async def open_browser(timeout_seconds: float) -> AsyncIterator[BrowserContext]:
    async with _one_browser_at_a_time, async_playwright() as playwright:
        browser = await playwright.chromium.launch(args=LOW_MEMORY_ARGS)
        try:
            context = await browser.new_context(service_workers="block")
            context.set_default_timeout(timeout_seconds * 1000)
            await context.route("**/*", _skip_heavy_files)
            yield context
        finally:
            await browser.close()
