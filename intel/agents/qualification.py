"""Qualification Agent: transparent weighted scoring. Missing information scores zero and is labelled unknown."""
import re

from django.db import transaction

from crm.models import WEIGHT_LABELS, Prospect, log
from crm.utils import split_terms
from ..models import EvidenceSource, OpportunitySignal, QualificationResult, ResearchFinding
from .base import BaseAgent
from .verification import quote_match

JUDGE_SCHEMA = {"type": "object", "required": ["judgements", "explanation"], "properties": {
    "explanation": {"type": "string", "maxLength": 900},
    "judgements": {"type": "array", "maxItems": 6, "items": {"type": "object", "required": ["dimension", "fit", "reason", "quote"], "properties": {
        "dimension": {"type": "string", "enum": list(WEIGHT_LABELS)}, "fit": {"type": "number", "minimum": 0, "maximum": 1},
        "reason": {"type": "string", "maxLength": 300}, "quote": {"type": "string", "maxLength": 300}}}}}}


def has(term, hay):
    return re.search(r"(?<!\w)" + re.escape(term.lower()) + r"(?!\w)", hay) is not None


def keywords_from(text, minlen=5):
    words = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]+", text or "") if len(w) >= minlen}
    stop = {"their", "which", "about", "would", "there", "other", "these", "those", "being", "where", "while", "should", "could"}
    return sorted(words - stop)


def score_dimensions(icp, prospect, page_text, n_pages, n_verified, n_signals):
    """Return {dim: {score, basis, reason}} where basis is stated|page|unknown. Pure function: easy to unit test."""
    fields = f"{prospect.industry} {prospect.description}".lower()  # the company name alone is not evidence of industry
    page = (page_text or "").lower()
    d = {}

    # --- industry
    targets, excluded = icp.terms("target_industries"), icp.terms("excluded_industries")
    ex_hit = next((t for t in excluded if has(t, prospect.industry.lower()) or has(t, fields) or has(t, page[:6000])), None)
    if ex_hit:
        d["industry"] = dict(score=0.0, basis="stated", reason=f"Matches an excluded industry: “{ex_hit}”.", excluded=True)
    elif not targets:
        d["industry"] = dict(score=0.0, basis="unknown", reason="Your ideal customer profile lists no target industries, so industry fit cannot be judged.")
    else:
        t_stated = next((t for t in targets if has(t, prospect.industry.lower())), None)
        t_text = next((t for t in targets if has(t, fields) or has(t, page)), None)
        if t_stated:
            d["industry"] = dict(score=1.0, basis="stated", reason=f"Industry “{prospect.industry}” matches target “{t_stated}”.")
        elif t_text:
            d["industry"] = dict(score=0.7, basis="page", reason=f"Public text mentions target industry “{t_text}”, but the industry field is not set.")
        elif prospect.industry or page:
            d["industry"] = dict(score=0.0, basis="stated", reason="No target industry appears in the company's industry or public text.", mismatch=True)
        else:
            d["industry"] = dict(score=0.0, basis="unknown", reason="No industry information is available for this company.")

    # --- business model
    ctype = icp.terms("customer_type")
    if not ctype:
        d["business_model"] = dict(score=0.0, basis="unknown", reason="Your ideal customer profile has no target customer type.")
    else:
        hit = next((t for t in ctype if has(t, fields) or has(t, page)), None)
        if hit:
            d["business_model"] = dict(score=0.8, basis="page", reason=f"Public text refers to “{hit}”.")
        elif page or prospect.description:
            d["business_model"] = dict(score=0.0, basis="page", reason=f"No sign of the target customer type ({', '.join(ctype)}) in public text.", mismatch=True)
        else:
            d["business_model"] = dict(score=0.0, basis="unknown", reason="No text available to judge business model.")

    # --- characteristics
    prefs = icp.terms("preferred_characteristics") + icp.terms("business_size") + icp.terms("company_stage")
    excl_types = icp.terms("excluded_company_types")
    ex_type = next((t for t in excl_types if has(t, fields) or has(t, page[:6000])), None)
    if ex_type:
        d["characteristics"] = dict(score=0.0, basis="stated", reason=f"Looks like an excluded company type: “{ex_type}”.", excluded=True)
    elif not prefs:
        d["characteristics"] = dict(score=0.0, basis="unknown", reason="Your ideal customer profile lists no preferred characteristics.")
    else:
        hits = [t for t in prefs if has(t, fields) or has(t, page)]
        if hits:
            d["characteristics"] = dict(score=min(1.0, len(hits) / max(1, min(len(prefs), 3))), basis="page",
                                        reason=f"Matches {len(hits)} of {len(prefs)} preferred traits: {', '.join(hits[:4])}.")
        elif page or prospect.description:
            d["characteristics"] = dict(score=0.0, basis="page", reason="None of the preferred traits were found.", mismatch=True)
        else:
            d["characteristics"] = dict(score=0.0, basis="unknown", reason="No text available to check characteristics.")

    # --- problem relevance
    kws = keywords_from(f"{icp.pain_points} {icp.problems_solved}")
    if not kws:
        d["problem"] = dict(score=0.0, basis="unknown", reason="Your ideal customer profile lists no pain points or problems solved.")
    else:
        hits = [k for k in kws if has(k, page) or has(k, fields)]
        base = min(1.0, len(hits) / 4)
        bonus = 0.2 if n_signals else 0.0
        if hits or n_signals:
            d["problem"] = dict(score=min(1.0, base + bonus), basis="page",
                                reason=f"Public text touches {len(hits)} of your pain-point words" + (f" ({', '.join(hits[:4])})" if hits else "") +
                                       (f" and {n_signals} signal(s) were recorded." if n_signals else "."))
        elif page:
            d["problem"] = dict(score=0.0, basis="page", reason="No ICP pain-point language appears in public text.", mismatch=True)
        else:
            d["problem"] = dict(score=0.0, basis="unknown", reason="No text available to judge problem relevance.")

    # --- evidence
    s = 0.5 * min(n_pages, 3) / 3 + 0.5 * min(n_verified, 4) / 4
    d["evidence"] = dict(score=round(s, 2), basis="page" if n_pages else "unknown",
                         reason=f"{n_pages} public page(s) read and {n_verified} verified finding(s)." if n_pages
                         else "No public pages were read, so there is no evidence yet.")

    # --- geography
    geo = icp.terms("geographic_market")
    loc = prospect.location.lower()
    if not geo:
        d["geography"] = dict(score=0.0, basis="unknown", reason="Your ideal customer profile has no geographic market.")
    else:
        stated = next((g for g in geo if has(g, loc)), None)
        text_hit = next((g for g in geo if has(g, page[:8000])), None)
        if stated:
            d["geography"] = dict(score=1.0, basis="stated", reason=f"Located in “{prospect.location}”, matching “{stated}”.")
        elif text_hit:
            d["geography"] = dict(score=0.6, basis="page", reason=f"Public text mentions “{text_hit}”, but no location is recorded.")
        elif prospect.location:
            d["geography"] = dict(score=0.0, basis="stated", reason=f"“{prospect.location}” is outside the target market.", mismatch=True)
        else:
            d["geography"] = dict(score=0.0, basis="unknown", reason="No location is known for this company.")
    return d


def compose(icp, dims):
    weights = icp.normalized_weights()
    breakdown, total = {}, 0.0
    for k, w in weights.items():
        info = dims[k]
        pts = w * info["score"] * 100
        total += pts
        breakdown[k] = dict(label=WEIGHT_LABELS[k], weight=round(w * 100, 1), score=round(info["score"], 2),
                            points=round(pts, 1), basis=info["basis"], reason=info["reason"])
    score = int(round(total))
    ev = dims["evidence"]["score"]
    excluded = any(i.get("excluded") for i in dims.values())
    if excluded:
        label = "Excluded"
    elif ev < 0.2:
        label = "Insufficient evidence"
    else:
        label = "Strong fit" if score >= 70 else "Possible fit" if score >= 50 else "Weak fit"
    return score, label, breakdown, excluded


class QualificationAgent(BaseAgent):
    name, label = "qualification", "Qualification Agent"
    uses_ai = True

    def execute(self, prospect=None, execution=None, **kw):
        icp = self.ctx.icp
        if not icp:
            execution.detail["_status"] = "skipped"
            execution.summary = "No ICP is attached to this job, so qualification was skipped."
            return None
        sources = list(EvidenceSource.objects.filter(prospect=prospect, kind="page"))
        text = " ".join(s.content for s in sources)
        n_ver = ResearchFinding.objects.filter(prospect=prospect, verification__in=["verified", "partial"]).count()
        n_sig = OpportunitySignal.objects.filter(prospect=prospect, verification__in=["verified", "partial"]).count()
        dims = score_dimensions(icp, prospect, text, len(sources), n_ver, n_sig)
        ai_note = ""
        explanation = ""
        if self.ctx.llm and sources:
            dims, explanation, ai_note = self._ai_adjust(icp, prospect, dims, text)
        score, label, breakdown, excluded = compose(icp, dims)
        matches = [f"{v['label']}: {v['reason']}" for k, v in breakdown.items() if v["score"] >= 0.6]
        mismatches = [f"{v['label']}: {v['reason']}" for k, v in breakdown.items() if dims[k].get("mismatch") or dims[k].get("excluded")]
        unknowns = [f"{v['label']}: {v['reason']}" for k, v in breakdown.items() if v["basis"] == "unknown"]
        if not explanation:
            explanation = (f"{prospect.name} scores {score}/100 ({label}). "
                           + (f"Strongest: {max(breakdown.values(), key=lambda v: v['points'])['label']}. " if score else "")
                           + (f"{len(unknowns)} factor(s) had no information and scored zero instead of being guessed. " if unknowns else "")
                           + ai_note)
        with transaction.atomic():
            QualificationResult.objects.create(prospect=prospect, job=self.ctx.job, icp=icp, total_score=score, label=label,
                breakdown=breakdown, matches=matches, mismatches=mismatches, unknowns=unknowns, explanation=explanation)
            prospect.score, prospect.score_label = score, label
            update = ["score", "score_label", "updated_at"]
            if prospect.status in (Prospect.Status.NEW, Prospect.Status.RESEARCHING, Prospect.Status.REVIEW):
                ev_ok = breakdown["evidence"]["score"] >= 0.2
                new = (Prospect.Status.DISQUALIFIED if excluded else
                       Prospect.Status.QUALIFIED if (score >= 60 and ev_ok) else Prospect.Status.REVIEW)
                if new != prospect.status:
                    prospect.status = new
                    update.append("status")
                    from django.utils import timezone
                    prospect.status_changed_at = timezone.now()
                    update.append("status_changed_at")
            prospect.save(update_fields=update)
            log(prospect.user, "qualified", f"{prospect.name} scored {score}/100 ({label})", prospect)
        execution.summary = f"Scored {score}/100 — {label}. {len(matches)} match(es), {len(mismatches)} mismatch(es), {len(unknowns)} unknown."
        execution.detail.update({"score": score, "label": label})
        return score

    def _ai_adjust(self, icp, prospect, dims, text):
        try:
            data = self.llm_call(
                "You judge how well a company fits a seller's ICP. For each dimension you want to adjust, give fit 0-1, a reason and a "
                "VERBATIM quote from the company text that supports the judgement. Judgements without a verbatim quote are discarded. "
                "Also write a short plain-language explanation.",
                f"Your profile: {icp.summary_for_prompt()}\nCompany: {prospect.name} | {prospect.industry} | {prospect.location}\nText: {text[:6000]}",
                JUDGE_SCHEMA, max_tokens=1100)
        except Exception as exc:
            return dims, "", f"(AI assessment unavailable: {exc}.)"
        used = 0
        for j in data["judgements"]:
            if quote_match(j["quote"], text)[0] == "none":
                continue
            cur = dims[j["dimension"]]
            if cur.get("excluded"):
                continue
            cur["score"] = round((cur["score"] + j["fit"]) / 2, 2)
            cur["basis"] = "page"
            cur["reason"] += f" AI-assisted (quote-verified): {j['reason']}"
            cur.pop("mismatch", None)
            used += 1
        return dims, data["explanation"], f"{used} AI judgement(s) accepted after quote verification." if used else ""
