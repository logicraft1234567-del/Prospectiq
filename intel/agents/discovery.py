import re
from urllib.parse import urlparse

from django.utils import timezone

from crm.models import Prospect, log
from crm.utils import name_key, normalize_domain, normalize_url
from ..models import EvidenceSource
from ..providers import ProviderError
from .base import BaseAgent, RecoverableError, StepFailed

BLOCKED_DOMAINS = {"linkedin.com", "facebook.com", "twitter.com", "x.com", "instagram.com", "youtube.com", "wikipedia.org",
                   "crunchbase.com", "glassdoor.com", "indeed.com", "yelp.com", "reddit.com", "medium.com", "pinterest.com",
                   "tiktok.com", "g2.com", "capterra.com", "trustpilot.com", "zoominfo.com", "bloomberg.com", "forbes.com",
                   "github.com", "quora.com", "amazon.com", "tripadvisor.com", "yellowpages.com", "clutch.co", "apollo.io"}

QUERY_SCHEMA = {"type": "object", "required": ["queries"], "properties": {
    "queries": {"type": "array", "maxItems": 6, "items": {"type": "string", "maxLength": 160}}}}
EXTRACT_SCHEMA = {"type": "object", "required": ["companies"], "properties": {"companies": {
    "type": "array", "maxItems": 30, "items": {"type": "object", "required": ["index", "name"], "properties": {
        "index": {"type": "integer"}, "name": {"type": "string", "maxLength": 160},
        "industry": {"type": "string", "maxLength": 120}, "location": {"type": "string", "maxLength": 160},
        "is_company_site": {"type": "boolean"}}}}}}


def clean_company_name(title: str, url: str) -> str:
    t = re.split(r"\s[|\-–—:·]\s", title or "")[0].strip()
    t = re.sub(r"^(home|welcome to|about)\s*[-:]?\s*", "", t, flags=re.I).strip()
    if len(t) < 2 or len(t) > 80:
        host = normalize_domain(url).split(".")[0]
        t = host.replace("-", " ").title()
    return t


# Titles of "Top 10 ... companies" articles: these are lists about companies, not companies.
LISTICLE = re.compile(r"\b(top|best|leading)\b.{0,60}\b(companies|firms|startups|agencies)\b.{0,30}(\b20\d\d\b|$)|^\s*\d+\+?\s+(top|best|leading)\b|"
                      r"\btop\s+\d+|\blist of\b|how to choose|ultimate guide|what they are", re.I)


class DiscoveryAgent(BaseAgent):
    name, label = "discovery", "Discovery Agent"
    uses_ai = True

    def build_queries(self, params):
        icp = self.ctx.icp
        if self.ctx.llm:
            try:
                data = self.llm_call(
                    "You write web search queries that find company websites matching an ideal customer profile. "
                    "Return {\"queries\": [...]} with 3 to 5 concise queries. Do not invent company names.",
                    f"ICP: {icp.summary_for_prompt() if icp else {}}\nSearch brief: {params}", QUERY_SCHEMA, max_tokens=400)
                qs = [q.strip() for q in data["queries"] if q.strip()]
                if qs:
                    return qs[:5]
            except Exception:  # fall back to deterministic queries rather than fail discovery
                pass
        parts = lambda *xs: " ".join(x for x in xs if x)
        ind = params.get("industry") or (icp.terms("target_industries")[:1] or [""])[0] if icp else params.get("industry", "")
        loc = params.get("location") or (icp.geographic_market if icp else "")
        btype = params.get("business_type") or (icp.customer_type if icp else "")
        kw = params.get("keywords", "")
        qs = [parts(ind, btype, "companies", loc), parts(ind, "company", kw, loc), parts(kw, ind, "business", "official website", loc)]
        if params.get("description"):
            qs.append(params["description"][:150])
        if params.get("decision_maker_role"):
            qs.append(parts(ind, loc, params["decision_maker_role"], "company"))
        return [re.sub(r"\s+", " ", q).strip() for q in dict.fromkeys(qs) if q.strip()][:5]

    def execute(self, prospect=None, execution=None, params=None, **kw):
        params = params or {}
        if not self.ctx.providers:
            raise StepFailed("No search provider is configured. Upload a list or add companies by hand.")
        queries = self.build_queries(params)
        limit = max(3, min(int(params.get("max_prospects") or 8), 20))
        results, errors = {}, []
        for q in queries:
            for prov in self.ctx.providers:
                try:
                    for r in prov.search(q, 10):
                        dom = normalize_domain(r.url)
                        if not dom or LISTICLE.search(r.title or "") or any(dom == b or dom.endswith("." + b) for b in BLOCKED_DOMAINS):
                            continue
                        results.setdefault(dom, (r, q))
                    break
                except ProviderError as exc:
                    errors.append(str(exc))
        if not results:
            raise RecoverableError("; ".join(dict.fromkeys(errors)) or "The search returned no usable company websites.")
        items = list(results.items())[: limit * 2]
        meta = self._extract(items)
        created, existing = [], []
        for idx, (dom, (r, q)) in enumerate(items):
            if len(created) >= limit:
                break
            m = meta.get(idx, {})
            if m.get("is_company_site") is False:
                continue
            name = m.get("name") or clean_company_name(r.title, r.url)
            if Prospect.objects.filter(user=self.ctx.user, domain=dom).exists():
                existing.append(dom)
                continue
            site = f"{urlparse(r.url).scheme}://{urlparse(r.url).netloc}"
            p, was_new = Prospect.objects.get_or_create(
                user=self.ctx.user, domain=dom,
                defaults=dict(name=name[:200], website=site, industry=m.get("industry", "")[:160],
                              location=m.get("location", "")[:200], description=(r.snippet or "")[:1000],
                              source=Prospect.Source.WEB, source_url=r.url[:700], icp=self.ctx.icp,
                              discovered_at=timezone.now()))
            EvidenceSource.objects.get_or_create(
                prospect=p, url=r.url[:800],
                defaults=dict(title=r.title[:300], kind="search_result", provider=r.provider, snippet=(r.snippet or "")[:2000],
                              published_at=r.published, job=self.ctx.job))
            if was_new:
                created.append(p)
                log(self.ctx.user, "discovered", f"Discovered {p.name} via {r.provider}", p)
        execution.summary = (f"Ran {len(queries)} queries, found {len(results)} unique sites, saved {len(created)} new "
                             f"prospects, skipped {len(existing)} already in your list.")
        execution.detail = {"queries": queries, "new": [p.id for p in created], "duplicates": existing, "provider_errors": errors[:3]}
        return created

    def _extract(self, items):
        """Optional AI pass to tidy names/industry. Names must appear in the source text or they are discarded."""
        if not self.ctx.llm:
            return {}
        payload = [{"index": i, "title": r.title, "url": r.url, "snippet": r.snippet[:300]} for i, (_, (r, _q)) in enumerate(items)]
        try:
            data = self.llm_call("Extract company metadata from search results. Only use information present in each result. "
                                 "Set is_company_site=false for directories, news, listicles or marketplaces. Leave unknown fields empty.",
                                 f"Results: {payload}", EXTRACT_SCHEMA, max_tokens=1500)
        except Exception:
            return {}
        out = {}
        for c in data["companies"]:
            i = c["index"]
            if not 0 <= i < len(items):
                continue
            r = items[i][1][0]
            hay = name_key(f"{r.title} {r.url} {r.snippet}")
            if name_key(c["name"]) and name_key(c["name"]) in hay:
                out[i] = c
            else:
                c = dict(c, name="")
                out[i] = c
        return out


def website_prospect(ctx, url):
    """Create (or reuse) a prospect from one user-supplied website URL."""
    url = normalize_url(url)
    dom = normalize_domain(url)
    if not dom:
        raise StepFailed("That website address is not valid.")
    p, created = Prospect.objects.get_or_create(
        user=ctx.user, domain=dom,
        defaults=dict(name=dom.split(".")[0].title(), website=f"{url.split('/')[0]}//{dom}" if False else url,
                      source=Prospect.Source.WEBSITE, source_url=url, icp=ctx.icp))
    return p, created
