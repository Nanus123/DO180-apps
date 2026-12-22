"""Company news through the user's own SearXNG container.

SearXNG runs locally but forwards each query to public search engines, so queries are
built by the app from a company name or ticker only, and every one is logged."""
import httpx

from . import config, net


class SearchUnavailable(RuntimeError):
    pass


def enabled() -> bool:
    return bool(config.SEARXNG_URL) and not config.OFFLINE_MODE


def search(query: str, category: str = "news", limit: int = 6, time_range: str = "month") -> list[dict]:
    if not enabled():
        raise SearchUnavailable("Web research is switched off (offline mode or no SEARXNG_URL).")
    if not net.is_local_url(config.SEARXNG_URL):
        raise SearchUnavailable("SEARXNG_URL must point to your own machine or network.")
    params = {"q": query, "format": "json", "categories": category, "safesearch": 1}
    if time_range:
        params["time_range"] = time_range
    logged = str(httpx.URL(f"{config.SEARXNG_URL}/search", params=params))
    try:
        response = httpx.get(f"{config.SEARXNG_URL}/search", params=params, timeout=25, trust_env=False,
                             headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        net.log_request("searxng", logged, f"error: {type(exc).__name__}")
        raise SearchUnavailable(f"Cannot reach SearXNG at {config.SEARXNG_URL}. Check the port in SEARXNG_URL.") from exc
    net.log_request("searxng", logged, str(response.status_code))
    if response.status_code == 403:
        raise SearchUnavailable("SearXNG refused the request. Enable the JSON format in its settings.yml "
                                "(search → formats → json) and restart the container.")
    try:
        response.raise_for_status()
        results = response.json().get("results", [])
    except (httpx.HTTPError, ValueError) as exc:
        raise SearchUnavailable(f"SearXNG answered {response.status_code} without usable JSON.") from exc
    return parse_results(results, limit)


def parse_results(results: list[dict], limit: int) -> list[dict]:
    out, seen = [], set()
    for item in results:
        url, title = item.get("url") or "", (item.get("title") or "").strip()
        if not title or not url.startswith(("https://", "http://")) or url in seen:
            continue
        seen.add(url)
        out.append({"title": title[:200], "url": url, "snippet": (item.get("content") or "")[:400],
                    "date": str(item.get("publishedDate") or "")[:10]})
        if len(out) >= limit:
            break
    return out


def status() -> dict:
    """Cheap reachability check that sends no search to any engine."""
    if not enabled():
        return {"enabled": False, "reachable": False, "url": config.SEARXNG_URL}
    try:
        ok = net.is_local_url(config.SEARXNG_URL) and \
            httpx.get(f"{config.SEARXNG_URL}/healthz", timeout=4, trust_env=False).status_code < 500
    except httpx.HTTPError:
        ok = False
    return {"enabled": True, "reachable": ok, "url": config.SEARXNG_URL}
