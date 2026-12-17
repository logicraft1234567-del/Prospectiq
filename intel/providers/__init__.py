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
HOWTO = {
    "groq": "Create a key at console.groq.com, then paste it here or set GROQ_API_KEY on the server.",
    "tavily": "Create a key at tavily.com, then paste it here or set TAVILY_API_KEY on the server.",
}


def resolve_key(user, provider):
    """(key, source) where source is 'account', 'server' or ''."""
    from accounts.models import IntegrationConfiguration
    cfg = IntegrationConfiguration.objects.filter(user=user, provider=provider).first()
    if cfg and not cfg.enabled:
        return "", "disabled"
    if cfg and cfg.get_key():
        return cfg.get_key(), "account"
    env = getattr(settings, ENV_KEYS[provider], "")
    return (env, "server") if env else ("", "")


def get_search_providers(user):
    out = []
    for name in ("tavily",):
        key, _ = resolve_key(user, name)
        if key:
            out.append(PROVIDER_CLASSES[name](key))
    return out


def provider_status(user):
    from accounts.models import IntegrationConfiguration
    rows = []
    for name, label in IntegrationConfiguration.PROVIDERS:
        key, source = resolve_key(user, name)
        cfg = IntegrationConfiguration.objects.filter(user=user, provider=name).first()
        if source == "disabled":
            state, msg = "disabled", "Turned off for your account."
        elif not key:
            state, msg = "unconfigured", HOWTO[name]
        elif cfg and cfg.status == "connected" and source == "account":
            state, msg = "connected", cfg.status_message or "Key validated."
        elif cfg and cfg.status == "failed" and source == "account":
            state, msg = "failed", cfg.status_message
        else:
            state, msg = "unverified", "A key is present but has not been validated yet. Use Test connection."
        rows.append({"name": name, "label": label, "state": state, "message": msg, "source": source,
                     "masked": cfg.masked_key if cfg else "", "model": (cfg.model_name if cfg else "") or settings.GROQ_MODEL,
                     "last_validated": cfg.last_validated_at if cfg else None,
                     "role": "Reads pages and writes your messages" if name == "groq" else "Finds companies and news on the web"})
    return rows


def validate_provider(user, provider):
    """Make one real, minimal call. Returns (ok, message). Never reports success without a successful call."""
    key, _ = resolve_key(user, provider)
    if not key:
        return False, "No API key to validate. " + HOWTO[provider]
    try:
        if provider == "groq":
            from .. import llm
            from accounts.models import IntegrationConfiguration
            cfg = IntegrationConfiguration.objects.filter(user=user, provider="groq").first()
            client = llm.LLMClient(key, (cfg.model_name if cfg and cfg.model_name else settings.GROQ_MODEL))
            client.chat_json("Return {\"ok\": true}.", "ping", {"type": "object", "required": ["ok"]}, max_tokens=20)
            return True, f"Connected. Model {client.model} responded."
        PROVIDER_CLASSES[provider](key).search("prospectiq connection test", 1)
        return True, "Connected. A test search succeeded."
    except (ProviderError, Exception) as exc:  # noqa: BLE001 - surface a readable reason
        return False, f"Validation failed: {exc}"
