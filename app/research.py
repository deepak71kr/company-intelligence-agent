"""Collects signals from every source. One broken source never stops the others."""

import asyncio
import logging
from collections.abc import Awaitable
from dataclasses import dataclass

import httpx
from playwright.async_api import BrowserContext

from app.identity import domain_of
from app.sources import github, news, website, wikipedia
from app.sources.browser import open_browser
from app.sources.common import Finding, SourceError, new_http_client

logger = logging.getLogger(__name__)
HTTP_SOURCE_SECONDS = 30


@dataclass(frozen=True)
class Research:
    website: str | None
    findings: list[Finding]


async def _safely(source: str, seconds: float, work: Awaitable[list[Finding]]) -> list[Finding]:
    try:
        async with asyncio.timeout(seconds):
            return await work
    except SourceError as error:
        reason = str(error)
    except TimeoutError:
        reason = f"No answer within {seconds:.0f} seconds"
    except httpx.HTTPStatusError as error:
        reason = f"HTTP {error.response.status_code}"
    except Exception as error:  # a source must never stop the run
        logger.exception("Source %s failed", source)
        reason = f"Unexpected problem ({type(error).__name__})"
    return [Finding(source, False, error=reason)]


async def research(name: str, given_website: str | None, browser_seconds: float) -> Research:
    given = given_website if domain_of(given_website or "") else None
    async with new_http_client() as client:
        entity, lookup_error = None, None
        try:
            async with asyncio.timeout(HTTP_SOURCE_SECONDS):
                entity = await wikipedia.find_entity(client, name, given)
        except Exception as error:  # the lookup is a bonus; continue without it
            logger.warning("Wikidata lookup failed: %s", type(error).__name__)
            lookup_error = "Wikidata could not be reached"
        site = given or (entity.website if entity else None)

        async def from_wikipedia() -> list[Finding]:
            if lookup_error:
                raise SourceError(lookup_error)
            return await wikipedia.collect(client, entity)

        async def from_website(context: BrowserContext) -> list[Finding]:
            nonlocal site
            site = site or await website.guess_website(context, name)
            if site is None:
                raise SourceError("No website could be found for this company")
            return await website.collect(context, site)

        async def from_browser() -> list[Finding]:
            async with open_browser(browser_seconds) as context:
                await context.route("**/*", website.block_private_addresses)
                findings = await _safely("website", browser_seconds, from_website(context))
                if entity and entity.article:
                    facts = wikipedia.collect_fact_box(context, entity)
                    findings += await _safely("wikipedia", browser_seconds, facts)
                return findings

        results = await asyncio.gather(
            _safely("news", HTTP_SOURCE_SECONDS, news.collect(client, name)),
            _safely("wikipedia", HTTP_SOURCE_SECONDS, from_wikipedia()),
            _safely("website", browser_seconds * 3, from_browser()),
        )
        # GitHub runs last because it uses the website to confirm the match.
        results.append(
            await _safely("github", HTTP_SOURCE_SECONDS, github.collect(client, name, site))
        )
    return Research(website=site, findings=[f for group in results for f in group])
