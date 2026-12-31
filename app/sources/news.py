"""Recent headlines from Google News RSS. Each headline is separate evidence."""

import re

import feedparser
import httpx

from app.identity import clean_name
from app.sources.common import Finding, SourceError, get

FEED = "https://news.google.com/rss/search"
MAX_HEADLINES = 8
# Companies rarely say "we have no AI team", but they do announce who they buy technology from.
SUPPLIER_NEWS = (
    "(partners OR partnership OR selects OR deploys OR implements) "
    "(AI OR automation OR software OR technology) when:2y"
)
MAX_SUPPLIER_HEADLINES = 5


def mentions(name: str, text: str) -> bool:
    words = r"\s+".join(map(re.escape, clean_name(name).split()))
    plain = re.sub(r"[^\w]+", " ", text).casefold()
    return bool(words) and re.search(rf"\b{words}\b", plain) is not None


async def _headlines(client: httpx.AsyncClient, name: str, extra: str, limit: int) -> list[Finding]:
    query = name.replace('"', " ")
    response = await get(client, FEED, q=f'"{query}" {extra}', hl="en-IN", gl="IN", ceid="IN:en")
    findings = []
    for entry in feedparser.parse(response.content).entries:
        publisher = entry.get("source", {}).get("title", "")
        headline = entry.get("title", "").removesuffix(f" - {publisher}")
        if mentions(name, headline):
            text = f"{headline} ({publisher}, {entry.get('published', 'undated')})"
            findings.append(Finding("news", True, entry.get("link"), text))
        if len(findings) == limit:
            break
    return findings


async def collect(client: httpx.AsyncClient, name: str) -> list[Finding]:
    findings = await _headlines(client, name, "when:1y", MAX_HEADLINES)
    try:
        findings += await _headlines(client, name, SUPPLIER_NEWS, MAX_SUPPLIER_HEADLINES)
    except (SourceError, httpx.HTTPError):
        pass  # the general headlines are still useful
    unique = {finding.content: finding for finding in findings}
    if not unique:
        raise SourceError("No recent headlines mention this company")
    return list(unique.values())
