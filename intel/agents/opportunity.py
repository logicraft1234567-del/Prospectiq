import re

from django.db import transaction

from crm.utils import split_terms
from ..models import EvidenceSource, OpportunitySignal
from .base import BaseAgent

SIGNAL_SCHEMA = {"type": "object", "required": ["signals"], "properties": {"signals": {
    "type": "array", "maxItems": 8, "items": {"type": "object",
        "required": ["signal_type", "description", "classification", "source_index", "quote"], "properties": {
        "signal_type": {"type": "string", "enum": ["expansion", "hiring", "launch", "funding", "pain", "operations", "other"]},
        "description": {"type": "string", "maxLength": 400}, "why_relevant": {"type": "string", "maxLength": 500},
        "classification": {"type": "string", "enum": ["verified_fact", "inference", "hypothesis"]},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "source_index": {"type": "integer"}, "quote": {"type": "string", "maxLength": 400}}}}}}

PATTERNS = [
    ("hiring", r"(we(?:'|’)re hiring|we are hiring|now hiring|open (?:positions|roles)|current openings|join our team)", "The site says the company is hiring"),
    ("expansion", r"(new (?:office|location|branch|facility|warehouse|store|plant|clinic|studio)|expand(?:s|ed|ing)? (?:into|to|our|its)|opening (?:a|our) new)", "The site mentions expansion"),
    ("launch", r"((?:launch(?:es|ed|ing)?|introduc(?:es|ed|ing)|unveil(?:s|ed|ing)?|announc(?:es|ed|ing)) (?:our |its |a |the )?(?:new )?[A-Za-z])", "The site mentions a launch or announcement"),
    ("funding", r"((?:raised|secured|closed) (?:a |an )?\$?[\d.,]+\s?(?:[mMbBkK]\b|million|billion)|series [a-d]\b|seed round)", "The site mentions funding"),
]


def sentence_around(text, start, end, cap=280):
    left = max(text.rfind(". ", 0, start), text.rfind("! ", 0, start), text.rfind("? ", 0, start))
    right_candidates = [i for i in (text.find(". ", end), text.find("! ", end), text.find("? ", end)) if i != -1]
    right = min(right_candidates) + 1 if right_candidates else min(len(text), end + 160)
    s = text[left + 2 if left != -1 else 0:right].strip()
    return s[:cap]


class OpportunityAgent(BaseAgent):
    name, label = "opportunity", "Opportunity Intelligence Agent"
    uses_ai = True

    def execute(self, prospect=None, execution=None, **kw):
        sources = list(EvidenceSource.objects.filter(prospect=prospect, kind="page"))
        made = 0
        with transaction.atomic():
            made += self._rules(prospect, sources)
            if self.ctx.llm and sources:
                made += self._ai(prospect, sources)
        execution.summary = (f"Recorded {made} opportunity signal(s)." if made else
                             "No opportunity signals were found in the public pages that were read. Nothing was assumed.")
        return made

    def _rules(self, prospect, sources):
        made, seen = 0, set()
        icp = self.ctx.icp
        pains = [t.lower() for t in split_terms(icp.pain_points)] if icp else []
        for src in sources:
            text = src.content
            for stype, rx, label in PATTERNS:
                m = re.search(rx, text, re.I)
                if m and (stype, src.id) not in seen:
                    seen.add((stype, src.id))
                    q = sentence_around(text, m.start(), m.end())
                    OpportunitySignal.objects.create(prospect=prospect, job=self.ctx.job, signal_type=stype,
                        description=f"{label}: “{q[:200]}”", classification="verified_fact", confidence="medium",
                        source=src, quote=q, event_date=src.published_at)
                    made += 1
            for term in pains[:12]:
                if len(term) > 4 and term in text.lower() and ("pain", term) not in seen:
                    seen.add(("pain", term))
                    i = text.lower().index(term)
                    q = sentence_around(text, i, i + len(term))
                    OpportunitySignal.objects.create(prospect=prospect, job=self.ctx.job, signal_type="pain",
                        description=f"The website text mentions “{term}”, a pain point from your ICP. This shows the topic appears publicly; it does not confirm the company has the problem.",
                        classification="verified_fact", confidence="low", source=src, quote=q, event_date=src.published_at)
                    made += 1
        return made

    def _ai(self, prospect, sources):
        icp = self.ctx.icp
        blocks = [f"[{i}] {s.url}\n{s.content[:4000]}" for i, s in enumerate(sources)]
        try:
            data = self.llm_call(
                "You find buying signals for a seller. The seller's offer and ICP are given. Use ONLY the supplied page text. "
                "Each signal must include source_index and a verbatim quote. Use classification verified_fact only when the quote "
                "states the signal directly, inference when it follows from the quote, hypothesis when speculative. Do not claim the "
                "company has a problem unless the text says so. Return no signals if none exist.",
                f"Seller ICP: {icp.summary_for_prompt() if icp else {}}\nCompany: {prospect.name}\nPages:\n" + "\n\n".join(blocks),
                SIGNAL_SCHEMA, max_tokens=1800)
        except Exception as exc:
            self.ctx.shared.setdefault("warnings", []).append(f"AI opportunity analysis failed: {exc}")
            return 0
        made = 0
        for s in data["signals"]:
            if not 0 <= s["source_index"] < len(sources):
                continue
            src = sources[s["source_index"]]
            OpportunitySignal.objects.create(prospect=prospect, job=self.ctx.job, signal_type=s["signal_type"],
                description=s["description"], why_relevant=s.get("why_relevant", ""), classification=s["classification"],
                confidence=s.get("confidence", "low"), source=src, quote=s["quote"], event_date=src.published_at)
            made += 1
        return made
