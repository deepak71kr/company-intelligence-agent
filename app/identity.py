"""Decides when two Sheet rows mean the same company."""

import re
import unicodedata
from urllib.parse import urlsplit

LEGAL_SUFFIXES = {
    "inc", "llc", "ltd", "limited", "pvt", "private", "corp", "corporation", "co", "plc", "gmbh",
}  # fmt: skip


def clean_name(name: str) -> str:
    """'Zomato Pvt. Ltd.' -> 'zomato'."""
    text = unicodedata.normalize("NFKC", name).casefold()
    words = re.sub(r"[^\w]+", " ", text).split()
    while len(words) > 1 and words[-1] in LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def domain_of(website: str) -> str | None:
    """'https://www.Zomato.com/india' -> 'zomato.com'. None if it isn't a web address."""
    website = website.strip()
    if not website:
        return None
    if "://" not in website:
        website = f"https://{website}"
    try:
        parts = urlsplit(website)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        return None
    if parts.scheme not in {"http", "https"} or "." not in host:
        return None
    return host.removeprefix("www.")


def aliases_for(name: str, website: str | None) -> list[str]:
    """Lookup keys, strongest first. A website beats a name, because names can clash."""
    domain = domain_of(website or "")
    return [f"domain:{domain}"] if domain else [f"name:{clean_name(name)}"]
