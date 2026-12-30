"""Wikidata finds the right company; Wikipedia describes it."""

import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx
from playwright.async_api import BrowserContext

from app.identity import clean_name, domain_of
from app.sources.common import Finding, SourceError, get

WIKIDATA = "https://www.wikidata.org/w/api.php"
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
OFFICIAL_WEBSITE = "P856"
MAX_CHARACTERS = 2000


@dataclass(frozen=True)
class Entity:
    website: str
    article: str | None


def same_site(first: str | None, second: str | None) -> bool:
    a, b = domain_of(first or ""), domain_of(second or "")
    return bool(a and b) and (a == b or a.endswith(f".{b}") or b.endswith(f".{a}"))


async def find_entity(client: httpx.AsyncClient, name: str, website: str | None) -> Entity | None:
    """Accept an entry only if its name matches and it has an official website.

    That rule separates Apple the company from apple the fruit. If we already know the
    website, the entry's website must match it too.
    """
    search = await get(
        client, WIKIDATA, action="wbsearchentities", search=name, language="en", limit=7,
        format="json",
    )  # fmt: skip
    ids = [
        item["id"]
        for item in search.json().get("search", [])
        if clean_name(item.get("match", {}).get("text", "")) == clean_name(name)
        or clean_name(item.get("label", "")) == clean_name(name)
    ]
    if not ids:
        return None
    details = await get(
        client, WIKIDATA, action="wbgetentities", ids="|".join(ids), props="claims|sitelinks",
        sitefilter="enwiki", format="json",
    )  # fmt: skip
    entities = details.json().get("entities", {})
    for entity_id in ids:
        entity = entities.get(entity_id, {})
        claims = [
            claim
            for claim in entity.get("claims", {}).get(OFFICIAL_WEBSITE, [])
            if claim.get("rank") != "deprecated" and "datavalue" in claim["mainsnak"]
        ]
        sites = [claim["mainsnak"]["datavalue"]["value"] for claim in claims]
        # Global companies list a site per country. The main one is usually the shortest.
        sites.sort(key=len)
        if website:
            sites = [site for site in sites if same_site(site, website)]
        if sites:
            article = entity.get("sitelinks", {}).get("enwiki", {}).get("title")
            return Entity(website=sites[0], article=article)
    return None


async def collect(client: httpx.AsyncClient, entity: Entity | None) -> list[Finding]:
    if entity is None or entity.article is None:
        raise SourceError("No matching Wikipedia article")
    response = await get(
        client, WIKIPEDIA, action="query", prop="extracts|info", inprop="url", explaintext=1,
        exintro=1, redirects=1, titles=entity.article, format="json", formatversion=2,
    )  # fmt: skip
    page = response.json()["query"]["pages"][0]
    text = (page.get("extract") or "").strip()
    if not text:
        raise SourceError("The Wikipedia article is empty")
    return [Finding("wikipedia", True, page["fullurl"], text[:MAX_CHARACTERS])]


async def collect_fact_box(context: BrowserContext, entity: Entity | None) -> list[Finding]:
    """Read the article's fact box (staff, revenue, founders) in the real browser.

    Many large companies block automated visits to their own site. This public page
    welcomes them, so those companies still get a browser signal.
    """
    if entity is None or entity.article is None:
        raise SourceError("No matching Wikipedia article")
    page = await context.new_page()
    try:
        title = quote(entity.article.replace(" ", "_"))
        await page.goto(f"https://en.wikipedia.org/wiki/{title}", wait_until="domcontentloaded")
        box = page.locator("table.infobox").first
        if not await box.count():
            raise SourceError("The Wikipedia article has no fact box")
        text = re.sub(r"\[\w+\]", "", await box.inner_text())
        text = re.sub(r"\s*\n\s*", "\n", text.replace("\t", ": ")).strip()
        return [Finding("wikipedia", True, page.url, f"Fact box:\n{text[:MAX_CHARACTERS]}")]
    finally:
        await page.close()
