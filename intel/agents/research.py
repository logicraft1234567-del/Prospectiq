import re
from datetime import date

from django.db import transaction
from django.utils import timezone

from crm.utils import name_key
from ..extract import parse_page
from ..models import EvidenceSource, ResearchFinding
from ..netsafe import FetchError, UnsafeURL, safe_fetch
from ..providers import ProviderError
from .base import BaseAgent, StepFailed

FINDINGS_SCHEMA = {"type": "object", "required": ["findings"], "properties": {"findings": {
    "type": "array", "maxItems": 14, "items": {"type": "object",
        "required": ["category", "statement", "classification", "source_index", "quote"], "properties": {
        "category": {"type": "string", "enum": ["overview", "product", "business_model", "development", "challenge", "other"]},
        "statement": {"type": "string", "maxLength": 400},
        "classification": {"type": "string", "enum": ["verified_fact", "inference", "hypothesis"]},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "source_index": {"type": "integer"},
        "quote": {"type": "string", "maxLength": 400},
        "fact_key": {"type": "string", "maxLength": 40}, "fact_value": {"type": "string", "maxLength": 120}}}}}}

PAGE_ORDER = ["contact", "about", "products", "team", "news", "careers"]


class ResearchAgent(BaseAgent):
    name, label = "research", "Research Agent"
    uses_ai = True

    def execute(self, prospect=None, execution=None, **kw):
        if not prospect.website:
            raise StepFailed("This prospect has no website to research. Add one on the prospect page.")
        # Re-research replaces the previous machine-generated findings so retries never create duplicates.
        ResearchFinding.objects.filter(prospect=prospect).delete()
        from ..models import OpportunitySignal
        OpportunitySignal.objects.filter(prospect=prospect).delete()
        sources, notes = [], []
        try:
            home = safe_fetch(prospect.website)
        except (UnsafeURL, FetchError) as exc:
            raise StepFailed(f"Could not read {prospect.website}: {exc}")
        pages = [(home.url, parse_page(home.text, home.url))]
        seen = {home.url.rstrip("/")}
        for kind in PAGE_ORDER:
            if len(pages) >= 5:
                break
            link = pages[0][1].links.get(kind)
            if not link or link.rstrip("/") in seen:
                continue
            seen.add(link.rstrip("/"))
            try:
                f = safe_fetch(link)
                pages.append((f.url, parse_page(f.text, f.url)))
            except (UnsafeURL, FetchError) as exc:
                notes.append(f"Skipped {link}: {exc}")
        shared = self.ctx.shared.setdefault(prospect.id, {"emails": [], "phones": [], "linkedin": [], "org": {}, "team_url": None})
        with transaction.atomic():
            for url, pd in pages:
                src, _ = EvidenceSource.objects.update_or_create(
                    prospect=prospect, url=url[:800],
                    defaults=dict(title=pd.title[:300], kind="page", provider="website", content=pd.text, snippet=pd.description,
                                  content_hash=pd.content_hash, http_status=200, published_at=pd.published,
                                  fetched_at=timezone.now(), job=self.ctx.job))
                sources.append((src, pd))
                shared["emails"] += [(e, url) for e in pd.emails]
                shared["phones"] += [(p, url) for p in pd.phones]
                shared["linkedin"] += [(l, url) for l in pd.linkedin]
                shared["org"] = shared["org"] or pd.org
                if "team" in pd.links and pages[0][0] == url:
                    shared["team_url"] = pd.links["team"]
            self._update_prospect(prospect, sources[0][1])
            n = self._findings(prospect, sources)
            n += self._news(prospect, notes)
        execution.summary = f"Read {len(sources)} public page(s) and recorded {n} finding(s) with source URLs."
        execution.detail = {"pages": [s.url for s, _ in sources], "notes": notes[:6]}
        return sources

    def _update_prospect(self, prospect, home):
        changed = []
        org_name = (home.org or {}).get("name")
        if org_name and (prospect.source != "manual" and prospect.source != "csv") and prospect.name.lower() == prospect.domain.split(".")[0]:
            prospect.name, _ = org_name[:200], changed.append("name")
        if not prospect.description and (home.description or home.org.get("description")):
            prospect.description, _ = (home.description or home.org.get("description"))[:1000], changed.append("description")
        addr = (home.org or {}).get("address")
        if addr and not prospect.location:
            prospect.location, _ = addr[:200], changed.append("location")
        if changed:
            prospect.save()

    def _findings(self, prospect, sources):
        made = 0
        if self.ctx.llm:
            blocks = [f"[{i}] URL: {s.url}\nTITLE: {s.title}\nTEXT: {pd.text[:4500]}" for i, (s, pd) in enumerate(sources)]
            try:
                data = self.llm_call(
                    "You research a company from its own public web pages for a sales team. Report only what the pages support. "
                    "Every finding needs source_index and a VERBATIM quote (max 300 chars) copied from that page. "
                    "classification: verified_fact = the page states it; inference = reasonable conclusion from quoted text; "
                    "hypothesis = a guess with weak support. Never invent facts. Cover products/services, business model, "
                    "and any public developments. For founding year or headcount set fact_key (founded_year|employee_count) "
                    "and fact_value.", f"Company: {prospect.name}\nPages:\n" + "\n\n".join(blocks), FINDINGS_SCHEMA, max_tokens=2200)
                for f in data["findings"]:
                    if not 0 <= f["source_index"] < len(sources):
                        continue
                    src = sources[f["source_index"]][0]
                    ResearchFinding.objects.create(
                        prospect=prospect, job=self.ctx.job, category=f["category"], statement=f["statement"],
                        classification=f["classification"], confidence=f.get("confidence", "low"), source=src, quote=f["quote"],
                        fact_key=f.get("fact_key", ""), fact_value=f.get("fact_value", ""), event_date=src.published_at)
                    made += 1
                return made
            except Exception as exc:  # AI failure should not discard the deterministic findings below
                self.ctx.shared.setdefault("warnings", []).append(f"AI extraction failed ({exc}); used rule-based extraction.")
        for src, pd in sources[:3]:
            if pd.description:
                ResearchFinding.objects.create(prospect=prospect, job=self.ctx.job, category="overview",
                    statement=f"The site describes the business as: {pd.description[:300]}", classification="verified_fact",
                    confidence="medium", source=src, quote=pd.description[:300], event_date=src.published_at)
                made += 1
            heads = [h for h in pd.headings if len(h) > 12][:4]
            if heads:
                ResearchFinding.objects.create(prospect=prospect, job=self.ctx.job, category="product",
                    statement="Page headings mention: " + "; ".join(heads), classification="verified_fact", confidence="medium",
                    source=src, quote=heads[0], event_date=src.published_at)
                made += 1
            m = re.search(r"(?:founded|established|since)\s+(?:in\s+)?((?:19|20)\d{2})", pd.text, re.I)
            if m:
                start = max(0, m.start() - 20)
                ResearchFinding.objects.create(prospect=prospect, job=self.ctx.job, category="overview",
                    statement=f"The site says the company was founded/established in {m.group(1)}.", classification="verified_fact",
                    confidence="medium", source=src, quote=pd.text[m.start():m.end() + 25].strip(), fact_key="founded_year", fact_value=m.group(1))
                made += 1
        return made

    def _news(self, prospect, notes):
        if not self.ctx.providers:
            notes.append("No search provider configured, so recent news was not searched.")
            return 0
        made = 0
        key = name_key(prospect.name)
        for prov in self.ctx.providers[:1]:
            try:
                results = prov.search(f'"{prospect.name}" news announcement', 6)
            except ProviderError as exc:
                notes.append(f"News search failed: {exc}")
                continue
            for r in results:
                hay = name_key(f"{r.title} {r.snippet}")
                if not key or key not in hay or made >= 3:
                    continue
                src, _ = EvidenceSource.objects.update_or_create(
                    prospect=prospect, url=r.url[:800],
                    defaults=dict(title=r.title[:300], kind="search_result", provider=r.provider, snippet=r.snippet[:2000],
                                  published_at=r.published, fetched_at=timezone.now(), job=self.ctx.job))
                ResearchFinding.objects.create(
                    prospect=prospect, job=self.ctx.job, category="development", statement=f"Public coverage: {r.title[:250]}",
                    classification="verified_fact", confidence="medium", source=src, quote=r.title[:250], event_date=r.published)
                made += 1
        return made
