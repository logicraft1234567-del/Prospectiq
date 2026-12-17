import re

from django.db import transaction

from crm.models import ProspectContact
from ..models import EvidenceSource
from .base import BaseAgent
from .verification import quote_match

PEOPLE_SCHEMA = {"type": "object", "required": ["people"], "properties": {"people": {
    "type": "array", "maxItems": 8, "items": {"type": "object", "required": ["name", "role", "quote"], "properties": {
        "name": {"type": "string", "maxLength": 120}, "role": {"type": "string", "maxLength": 120},
        "quote": {"type": "string", "maxLength": 300}, "source_index": {"type": "integer"}}}}}}

DEPT = {"sales": "Sales", "info": "General enquiries", "hello": "General enquiries", "contact": "General enquiries",
        "support": "Support", "press": "Press", "media": "Press", "careers": "Recruiting", "jobs": "Recruiting",
        "partnerships": "Partnerships", "partner": "Partnerships", "enquiries": "General enquiries", "office": "General enquiries"}


class ContactIntelligenceAgent(BaseAgent):
    name, label = "contact", "Contact Intelligence Agent"
    uses_ai = True

    def execute(self, prospect=None, execution=None, **kw):
        shared = self.ctx.shared.get(prospect.id, {})
        created, missing = 0, []
        with transaction.atomic():
            for email, url in dict.fromkeys(shared.get("emails", [])):
                if ProspectContact.objects.filter(prospect=prospect, email=email).exists():
                    continue
                dept = DEPT.get(email.split("@")[0].lower(), "")
                ProspectContact.objects.create(prospect=prospect, email=email, department=dept, source_url=url,
                    verification="listed", notes="Email address printed on the source page.")
                created += 1
            for phone, url in dict.fromkeys(shared.get("phones", [])):
                if not ProspectContact.objects.filter(prospect=prospect, phone=phone).exists():
                    ProspectContact.objects.create(prospect=prospect, phone=phone, source_url=url, verification="listed",
                                                   notes="Telephone link on the source page.")
                    created += 1
            for link, url in dict.fromkeys(shared.get("linkedin", [])):
                if not ProspectContact.objects.filter(prospect=prospect, linkedin_url=link).exists():
                    ProspectContact.objects.create(prospect=prospect, linkedin_url=link, source_url=url, verification="listed",
                                                   notes="LinkedIn link published on the company website.")
                    created += 1
            people = self._people(prospect) if self.ctx.llm else 0
            created += people
        qs = ProspectContact.objects.filter(prospect=prospect)
        if not qs.exclude(email="").exists():
            missing.append("No public email address found")
        if not qs.exclude(name="").exists():
            missing.append("No named decision-maker found" + ("" if self.ctx.llm else " (AI is needed to read team pages)"))
        execution.summary = f"Recorded {created} publicly listed contact detail(s)." + (f" Missing: {'; '.join(missing)}." if missing else "")
        execution.detail = {"missing": missing}
        return created

    def _people(self, prospect):
        icp = self.ctx.icp
        sources = list(EvidenceSource.objects.filter(prospect=prospect, kind="page"))
        teamish = [s for s in sources if re.search(r"team|leader|about|people|management", s.url, re.I)] or sources[:1]
        made = 0
        blocks = [f"[{i}] {s.url}\n{s.content[:5000]}" for i, s in enumerate(teamish)]
        try:
            data = self.llm_call("List people named on these company pages together with their job title. Copy a verbatim quote that "
                                 "contains the person's name and title. Only include people explicitly named. Prefer roles matching: "
                                 f"{icp.decision_maker_roles if icp else 'executives and department heads'}.",
                                 "\n\n".join(blocks), PEOPLE_SCHEMA, max_tokens=900)
        except Exception as exc:
            self.ctx.shared.setdefault("warnings", []).append(f"AI contact extraction failed: {exc}")
            return 0
        for p in data["people"]:
            idx = p.get("source_index", 0)
            src = teamish[idx] if 0 <= idx < len(teamish) else teamish[0]
            ok_quote = quote_match(p["quote"], src.text)[0] in ("exact", "partial")
            if not (ok_quote and p["name"].lower() in src.text.lower() and p["role"].lower() in src.text.lower()):
                continue  # drop anything the page text does not literally support
            if ProspectContact.objects.filter(prospect=prospect, name__iexact=p["name"]).exists():
                continue
            ProspectContact.objects.create(prospect=prospect, name=p["name"], role=p["role"], source_url=src.url,
                                           verification="listed", notes="Name and title appear on the source page.")
            made += 1
        return made
