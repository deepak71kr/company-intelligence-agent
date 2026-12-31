"""Reads the company's own site in a real browser, the way a visitor would."""

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit

from playwright.async_api import BrowserContext, Page
from playwright.async_api import Error as PlaywrightError

from app.identity import clean_name, domain_of
from app.sources.common import Finding, SourceError
from app.sources.news import mentions
from app.sources.wikipedia import same_site

PAGE_TIMEOUT_MS = 25_000
NAT64 = ipaddress.ip_network("64:ff9b::/96")
MIN_CHARACTERS = 150
HOME_CHARACTERS, OTHER_CHARACTERS = 2500, 2000
OTHER_PAGES = {
    "careers": re.compile(r"\b(careers?|jobs|join us|we.?re hiring|work with us)\b", re.I),
    "about": re.compile(r"\b(about|about us|who we are|our story|company)\b", re.I),
}
BLOCKED = re.compile(
    r"captcha|verify (that )?you are (a )?human|are you a robot|just a moment|access denied"
    r"|unusual traffic|enable javascript and cookies",
    re.I,
)
PARKED = re.compile(
    r"domain (name )?(is|may be) for sale|buy this domain|parked (free|domain)", re.I
)
LINKS_SCRIPT = "els => els.map(e => ({text: (e.innerText || '').trim(), href: e.href}))"


async def _addresses(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        found = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    return [item[4][0].split("%")[0] for item in found]


def is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and ip in NAT64:  # an IPv4 address wrapped in IPv6: check the inside
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global


async def is_public(url: str) -> bool:
    """False for private networks, so a Sheet row can't make us browse internal pages."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return False
    if parts.scheme not in {"http", "https"} or not host or port not in {None, 80, 443}:
        return False
    addresses = await _addresses(host)
    return bool(addresses) and all(map(is_public_address, addresses))


def private_address_guard():
    """A rule for the browser. Each host is looked up once, since pages make many requests."""
    known: dict[str, bool] = {}

    async def guard(route) -> None:
        parts = urlsplit(route.request.url)
        site = f"{parts.scheme}://{parts.netloc}"
        if site not in known:
            known[site] = await is_public(route.request.url)
        if known[site]:
            await route.fallback()  # continue to the rule that skips images and trackers
        else:
            await route.abort()

    return guard


async def _open(page: Page, url: str) -> str:
    """Load a page and return its visible text. Never tries to get past a block."""
    if not await is_public(url):
        raise SourceError("The website address doesn't lead to a public site")
    try:
        response = await page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
        # Redirects skip the guard above, so check where we really ended up.
        server = await response.server_addr() if response else None
        if server and not is_public_address(server["ipAddress"].strip("[]")):
            raise SourceError("The website redirected to a private address")
        try:  # give script-built pages a moment to fill in
            await page.wait_for_function(
                "n => document.body && document.body.innerText.length > n",
                arg=600,
                timeout=8000,
                polling=500,
            )
        except PlaywrightError:
            pass
        text = re.sub(r"\s*\n\s*", "\n", await page.inner_text("body")).strip()
    except PlaywrightError as error:
        reason = re.search(r"net::(\w+)|Timeout", str(error))
        detail = reason.group(0) if reason else type(error).__name__
        raise SourceError(f"The page didn't load ({detail})") from error
    if BLOCKED.search(f"{await page.title()}\n{text[:600]}"):
        raise SourceError("The site blocks automated visits, so it was skipped")
    if response and response.status >= 400:
        raise SourceError(f"The page returned HTTP {response.status}")
    if len(text) < MIN_CHARACTERS:
        raise SourceError("The page has almost no text")
    return text


async def _find_links(page: Page, home: str) -> dict[str, str]:
    links = await page.eval_on_selector_all("a[href]", LINKS_SCRIPT)
    chosen = {}
    for kind, pattern in OTHER_PAGES.items():
        for link in links:
            url = urljoin(home, link["href"]).split("#")[0]
            path = urlsplit(url).path.replace("-", " ").replace("/", " ")
            wanted = len(link["text"]) < 40 and pattern.search(link["text"]) or pattern.search(path)
            if wanted and same_site(url, home) and url.rstrip("/") != home.rstrip("/"):
                chosen[kind] = url
                break
    return chosen


async def _guess(page: Page, name: str) -> str | None:
    """Try obvious addresses, and accept one only if the page itself uses the name.

    Returns the page's text and leaves it open, so it isn't loaded a second time.
    """
    slug = re.sub(r"[^a-z0-9]", "", clean_name(name))
    if len(slug) < 3:
        return None
    candidates = [f"https://{slug}.{ending}/" for ending in ("com", "in", "ai", "io", "co")]
    public = await asyncio.gather(*map(is_public, candidates))
    for url in [c for c, ok in zip(candidates, public, strict=True) if ok][:3]:
        try:
            text = await _open(page, url)
        except SourceError:
            continue
        title = await page.title()
        if mentions(name, title) and not PARKED.search(f"{title}\n{text}"):
            return text
    return None


async def collect(
    context: BrowserContext, name: str, website: str | None, extra_seconds: float
) -> tuple[str | None, list[Finding]]:
    """Read the home page, then careers and about if time allows. Returns the site used too."""
    page = await context.new_page()
    try:
        if website:
            text = await _open(page, website if "://" in website else f"https://{website}")
        else:
            text = await _guess(page, name)
            if text is None:
                raise SourceError("No website could be found for this company")
            website = f"https://{domain_of(page.url)}/"
        if PARKED.search(text):
            raise SourceError("The domain is parked, not a company site")
        home = page.url
        heading = [await page.title()]
        description = page.locator('meta[name="description"]').first
        if await description.count():
            heading.append(await description.get_attribute("content") or "")
        summary = "\n".join(filter(None, heading))[:500]
        findings = [Finding("website", True, home, f"{summary}\n{text[:HOME_CHARACTERS]}")]
        try:
            async with asyncio.timeout(extra_seconds):
                for kind, link in (await _find_links(page, home)).items():
                    try:
                        text = await _open(page, link)
                        findings.append(Finding("website", True, page.url, text[:OTHER_CHARACTERS]))
                    except SourceError as error:
                        findings.append(Finding("website", False, link, error=f"{kind}: {error}"))
        except TimeoutError:  # keep the home page we already have
            findings.append(Finding("website", False, home, error="No time left for more pages"))
        return website, findings
    finally:
        await page.close()
