"""Shared pieces for all sources."""

from dataclasses import dataclass

import httpx
from tenacity import RetryCallState, retry, retry_if_exception, stop_after_attempt

USER_AGENT = "company-intelligence-agent/0.1"
MAX_WAIT_SECONDS = 8


class SourceError(Exception):
    """An expected problem, worded so it can be shown to a person."""


@dataclass(frozen=True)
class Finding:
    """One piece of evidence, or one recorded failure."""

    source: str
    ok: bool
    url: str | None = None
    content: str | None = None
    error: str | None = None


def new_http_client(contact_url: str | None = None) -> httpx.AsyncClient:
    agent = f"{USER_AGENT} (+{contact_url})" if contact_url else USER_AGENT
    return httpx.AsyncClient(headers={"User-Agent": agent}, timeout=10, follow_redirects=True)


class RateLimited(SourceError):
    def __init__(self, wait_seconds: float = 2):
        super().__init__("Rate limit reached")
        self.wait_seconds = wait_seconds


def _is_temporary(error: BaseException) -> bool:
    if isinstance(error, RateLimited):
        return error.wait_seconds <= MAX_WAIT_SECONDS
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code >= 500
    return isinstance(error, httpx.TransportError)


def _wait(state: RetryCallState) -> float:
    error = state.outcome.exception()
    backoff = 2 ** (state.attempt_number - 1)
    return max(error.wait_seconds, backoff) if isinstance(error, RateLimited) else backoff


@retry(
    retry=retry_if_exception(_is_temporary), stop=stop_after_attempt(3), wait=_wait, reraise=True
)
async def get(
    client: httpx.AsyncClient, url: str, headers: dict | None = None, **params
) -> httpx.Response:
    response = await client.get(url, params=params, headers=headers)
    out_of_quota = response.headers.get("x-ratelimit-remaining") == "0"
    if response.status_code == 429 or (response.status_code == 403 and out_of_quota):
        wait = response.headers.get("retry-after", "")
        # GitHub's quota takes up to an hour to return, so waiting for it is pointless
        raise RateLimited(float(wait) if wait.isdigit() else 3600 if out_of_quota else 2)
    response.raise_for_status()
    if "/w/api.php" in url and "error" in response.json():
        raise RateLimited()  # Wikimedia reports overload inside a normal 200 answer
    return response
