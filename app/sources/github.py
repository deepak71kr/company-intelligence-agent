"""Public GitHub activity: a hint about in-house engineering."""

import httpx

from app.identity import clean_name
from app.sources.common import Finding, SourceError, get
from app.sources.wikipedia import same_site

API = "https://api.github.com"


async def collect(
    client: httpx.AsyncClient, name: str, website: str | None, token: str | None = None
) -> list[Finding]:
    headers = {"Authorization": f"Bearer {token}"} if token else None
    search = await get(client, f"{API}/search/users", headers, q=f"{name} type:org", per_page=3)
    compact = clean_name(name).replace(" ", "")
    for item in search.json().get("items", []):
        org = (await get(client, f"{API}/orgs/{item['login']}", headers)).json()
        same_name = item["login"].casefold().replace("-", "") == compact
        # A listed website must match ours. Without one, only an exact name will do.
        if org.get("blog") and website:
            matches = same_site(org["blog"], website)
        else:
            matches = same_name
        if matches:
            break
    else:
        raise SourceError("No GitHub organisation could be matched to this company")

    repos = (
        await get(client, f"{API}/orgs/{org['login']}/repos", headers, sort="pushed", per_page=8)
    ).json()  # fmt: skip
    lines = [f"GitHub organisation {org['login']} has {org['public_repos']} public repositories."]
    if org.get("description"):
        lines.append(f"Description: {org['description']}")
    lines += [
        f"Repository {repo['name']} ({repo['language'] or 'no language'}, last push "
        f"{(repo['pushed_at'] or 'unknown')[:10]}): "
        f"{(repo['description'] or 'no description')[:120]}"
        for repo in repos
        if not repo["fork"]
    ]
    return [Finding("github", True, org["html_url"], "\n".join(lines))]
