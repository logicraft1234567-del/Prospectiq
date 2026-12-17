"""Verification Agent: checks every finding/signal against the stored source text."""
import re
from datetime import timedelta
from difflib import SequenceMatcher

from django.db import transaction
from django.utils import timezone

from ..models import OpportunitySignal, ResearchFinding
from .base import BaseAgent

V = ResearchFinding.Verification
C = ResearchFinding.Classification


def _norm(s):
    s = (s or "").lower().replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", s)).strip()


def quote_match(quote, text):
    """('exact'|'partial'|'none', ratio). Exact = normalized quote is a substring of the source."""
    q, t = _norm(quote), _norm(text)
    if len(q) < 8:
        return "none", 0.0
    if q in t:
        return "exact", 1.0
    sm = SequenceMatcher(None, t, q, autojunk=False)
    matched = sum(b.size for b in sm.get_matching_blocks() if b.size >= 4)  # ignore accidental short overlaps
    ratio = matched / len(q)
    return ("partial" if ratio >= 0.8 else "none"), round(ratio, 2)


STALE_EVENT_DAYS = 548   # ~18 months
STALE_FETCH_DAYS = 90


def check_item(item):
    """Mutates classification / verification / confidence / note on a finding or signal. Returns a flag string or ''."""
    src, today = item.source, timezone.now().date()
    flags = []
    if item.classification == C.HYPOTHESIS and not item.quote:
        item.verification, item.confidence = V.UNSUPPORTED, "low"
        item.verification_note = "Hypothesis: no quote or source supports it."
        return "hypothesis"
    if not src or not src.url:
        item.classification, item.verification, item.confidence = C.HYPOTHESIS, V.UNSUPPORTED, "low"
        item.verification_note = "No source URL is attached, so this cannot be treated as a fact."
        return "no_source"
    match, ratio = quote_match(item.quote, src.text)
    if match == "exact":
        item.verification = V.VERIFIED
        item.verification_note = "Quote found verbatim in the stored source text."
        item.confidence = "high" if (item.event_date or src.published_at) else "medium"
    elif match == "partial":
        item.verification = V.PARTIAL
        item.verification_note = f"Quote only partly matches the source ({int(ratio * 100)}% overlap)."
        item.confidence = "low"
        if item.classification == C.FACT:
            item.classification = C.INFERENCE
        flags.append("partial")
    else:
        item.verification = V.UNSUPPORTED
        item.verification_note = "The quoted text was not found in the source, so the statement is treated as an unverified hypothesis."
        item.classification, item.confidence = C.HYPOTHESIS, "low"
        flags.append("unsupported")
    if item.classification == C.INFERENCE and item.verification == V.VERIFIED:
        item.confidence = "medium" if item.confidence == "high" else item.confidence
    ev = item.event_date or src.published_at
    if ev and (today - ev).days > STALE_EVENT_DAYS:
        item.verification_note += " Evidence is stale (older than 18 months)."
        item.confidence = "low" if item.confidence == "medium" else ("medium" if item.confidence == "high" else "low")
        flags.append("stale")
    elif not ev and src.kind == "page":
        item.verification_note += " Publication date unavailable."
    if src.fetched_at < timezone.now() - timedelta(days=STALE_FETCH_DAYS):
        item.verification_note += " Source was last read more than 90 days ago."
        flags.append("old_fetch")
    return ",".join(flags)


class VerificationAgent(BaseAgent):
    name, label = "verification", "Verification Agent"

    def execute(self, prospect=None, execution=None, **kw):
        counts = {"verified": 0, "partial": 0, "unsupported": 0, "contradicted": 0, "stale": 0}
        with transaction.atomic():
            findings = list(ResearchFinding.objects.filter(prospect=prospect).select_related("source"))
            signals = list(OpportunitySignal.objects.filter(prospect=prospect).select_related("source"))
            for it in findings + signals:
                flag = check_item(it)
                it.save()
                counts[it.verification if it.verification in counts else "unsupported"] += 1
                counts["stale"] += "stale" in flag
            # contradiction detection on shared fact keys
            groups = {}
            for f in findings:
                if f.fact_key and f.fact_value and f.verification in (V.VERIFIED, V.PARTIAL):
                    groups.setdefault(f.fact_key, []).append(f)
            for key, items in groups.items():
                if len({i.fact_value.strip().lower() for i in items}) > 1:
                    for i in items:
                        i.verification = V.CONTRADICTED
                        i.verification_note = f"Sources disagree on {key.replace('_', ' ')}: " + " vs ".join(sorted({x.fact_value for x in items}))
                        i.confidence = "low"
                        i.save()
                        counts["contradicted"] += 1
        execution.summary = (f"Checked {len(findings)} findings and {len(signals)} signals against source text: "
                             f"{counts['verified']} verified, {counts['partial']} partial, {counts['unsupported']} unsupported, "
                             f"{counts['contradicted']} contradicted, {counts['stale']} stale.")
        execution.detail = counts
        if counts["contradicted"] or counts["unsupported"]:
            execution.detail["_status"] = "review"
        return counts
