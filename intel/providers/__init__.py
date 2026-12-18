"""Search provider adapters + integration status/validation helpers."""
import re
from dataclasses import dataclass
from datetime import date

import requests
from django.conf import settings


class ProviderError(Exception):
    pass


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    provider: str
    published: date | None = None


def _parse_date(s):
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    try:
        return date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


class SearchProvider:
    name = ""
    label = ""

    def __init__(self, api_key):
        self.api_key = api_key

    def search(self, query: str, count: int = 10):
        raise NotImplementedError


class TavilyProvider(SearchProvider):
    name, label = "tavily", "Tavily Search"

    def search(self, query, count=10):
        try:
            r = requests.post("https://api.tavily.com/search", timeout=25,
                              headers={"Authorization": f"Bearer {self.api_key}"},
                              json={"query": query, "max_results": min(count, 10), "search_depth": "basic"})
        except requests.RequestException as exc:
            raise ProviderError(f"Tavily unreachable: {exc.__class__.__name__}")
        if r.status_code in (401, 403):
            raise ProviderError("Tavily rejected the API key.")
        if r.status_code >= 400:
            raise ProviderError(f"Tavily returned HTTP {r.status_code}.")
        return [SearchResult(x.get("title", ""), x.get("url", ""), x.get("content", ""), self.name,
                             _parse_date(x.get("published_date", ""))) for x in r.json().get("results", []) if x.get("url")]


PROVIDER_CLASSES = {"tavily": TavilyProvider}
ENV_KEYS = {"groq": "GROQ_API_KEY", "tavily": "TAVILY_API_KEY"}


def resolve_key(user, provider):
    """(key, source). Keys come only from the server environment."""
    env = getattr(settings, ENV_KEYS[provider], "")
    return (env, "server") if env else ("", "")


def get_search_providers(user):
    out = []
    for name in ("tavily",):
        key, _ = resolve_key(user, name)
        if key:
            out.append(PROVIDER_CLASSES[name](key))
    return out

