import httpx
import pytest
import respx

from app import research as research_module
from app.sources import common, github, news, website, wikipedia
from app.sources.common import Finding, RateLimited, SourceError, new_http_client


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    async def instant(_seconds):
        return None

    monkeypatch.setattr(common.get.retry, "sleep", instant)


def wikidata(website_url="https://www.zomato.com/", label="Zomato"):
    search = {"search": [{"id": "Q1", "label": label, "match": {"text": label}}]}
    claim = {"rank": "normal", "mainsnak": {"datavalue": {"value": website_url}}}
    entity = {"claims": {"P856": [claim]}, "sitelinks": {"enwiki": {"title": label}}}
    return [
        httpx.Response(200, json=search),
        httpx.Response(200, json={"entities": {"Q1": entity}}),
    ]


@respx.mock
async def test_overload_hidden_in_a_200_answer_is_retried():
    overloaded = httpx.Response(200, json={"error": {"code": "ratelimited"}})
    respx.get(wikipedia.WIKIDATA).mock(side_effect=[overloaded, *wikidata()])
    async with new_http_client() as client:
        entity = await wikipedia.find_entity(client, "Zomato", None)
    assert entity.website == "https://www.zomato.com/"


@respx.mock
async def test_entity_must_match_the_given_website():
    respx.get(wikipedia.WIKIDATA).mock(side_effect=wikidata())
    async with new_http_client() as client:
        assert await wikipedia.find_entity(client, "Zomato", "https://other.com") is None


@respx.mock
async def test_long_rate_limit_gives_up_at_once():
    route = respx.get("https://api.github.com/x").mock(
        return_value=httpx.Response(403, headers={"x-ratelimit-remaining": "0"})
    )
    async with new_http_client() as client:
        with pytest.raises(RateLimited):
            await common.get(client, "https://api.github.com/x")
    assert route.call_count == 1


@respx.mock
async def test_news_keeps_only_headlines_about_the_company():
    items = "".join(
        f"<item><title>{t} - Mint</title><link>https://n/{i}</link><source>Mint</source></item>"
        for i, t in enumerate(["Zomato expands", "Swiggy expands"])
    )
    feed = f"<rss><channel>{items}</channel></rss>"
    respx.get(news.FEED).mock(return_value=httpx.Response(200, text=feed))
    async with new_http_client() as client:
        findings = await news.collect(client, "Zomato Ltd")
    assert [f.content for f in findings] == ["Zomato expands (Mint, undated)"]


@respx.mock
async def test_github_rejects_a_same_named_organisation_with_another_website():
    org = {"login": "apollo", "blog": "https://apollo.dev"}
    respx.get(f"{github.API}/search/users").respond(json={"items": [{"login": "apollo"}]})
    respx.get(f"{github.API}/orgs/apollo").respond(json=org)
    async with new_http_client() as client:
        with pytest.raises(SourceError):
            await github.collect(client, "Apollo", "https://apollohospitals.com")


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("8.8.8.8", True),
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("169.254.169.254", False),
        ("::1", False),
        ("64:ff9b::808:808", True),
        ("64:ff9b::7f00:1", False),  # 127.0.0.1 wrapped in IPv6
        ("::ffff:10.0.0.5", False),
    ],
)
def test_private_addresses_are_refused(address, public):
    assert website.is_public_address(address) is public


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "http://localhost/", "https://8.8.8.8:5432/", "http://[bad"]
)
async def test_unsafe_urls_are_refused(url):
    assert await website.is_public(url) is False


def test_block_and_parked_pages_are_recognised():
    assert website.BLOCKED.search("Just a moment...")
    assert not website.BLOCKED.search("We automate customer support")
    assert website.PARKED.search("This domain is for sale")


async def test_one_broken_source_does_not_stop_another():
    async def broken():
        raise RuntimeError("secret detail")

    async def working():
        return [Finding("news", True, content="ok")]

    (failure,) = await research_module._safely("github", 1, broken())
    (success,) = await research_module._safely("news", 1, working())
    assert (failure.ok, success.ok) == (False, True)
    assert "secret detail" not in failure.error


@respx.mock
async def test_optional_token_and_contact_are_sent_only_when_set():
    route = respx.get("https://api.github.com/x").respond(json={})
    async with new_http_client("https://example.com/repo") as client:
        await common.get(client, "https://api.github.com/x", {"Authorization": "Bearer t"})
    async with new_http_client() as client:
        await common.get(client, "https://api.github.com/x")
    first, second = (call.request.headers for call in route.calls)
    assert (first["authorization"], "example.com/repo" in first["user-agent"]) == ("Bearer t", True)
    assert "authorization" not in second and "http" not in second["user-agent"]
