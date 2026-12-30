"""Recent headlines from Google News RSS. Each headline is separate evidence."""

import re

import feedparser
import httpx

from app.identity import clean_name
from app.sources.common import Finding, SourceError, get

FEED = "https://news.google.com/rss/search"
MAX_HEADLINES = 8


def mentions(name: str, text: str) -> bool:
    words = r"\s+".join(map(re.escape, clean_name(name).split()))
    plain = re.sub(r"[^\w]+", " ", text).casefold()
    return bool(words) and re.search(rf"\b{words}\b", plain) is not None


async def collect(client: httpx.AsyncClient, name: str) -> list[Finding]:
    query = name.replace('"', " ")
    response = await get(
        client, FEED, q=f'"{query}" when:1y', hl="en-IN", gl="IN", ceid="IN:en"
    )  # fmt: skip
    findings = []
    for entry in feedparser.parse(response.content).entries:
        publisher = entry.get("source", {}).get("title", "")
        headline = entry.get("title", "").removesuffix(f" - {publisher}")
        if mentions(name, headline):
            text = f"{headline} ({publisher}, {entry.get('published', 'undated')})"
            findings.append(Finding("news", True, entry.get("link"), text))
        if len(findings) == MAX_HEADLINES:
            break
    if not findings:
        raise SourceError("No recent headlines mention this company")
    return findings
