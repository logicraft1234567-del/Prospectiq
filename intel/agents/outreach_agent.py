"""Outreach Agent: drafts messages from verified findings only. Never sends anything."""
import re

from django.utils import timezone

from crm.models import ProspectContact
from outreach.models import OutreachDraft
from ..llm import get_llm
from ..models import AgentExecution, OpportunitySignal, ResearchFinding

DRAFT_SCHEMA = {"type": "object", "required": ["body", "rationale", "references"], "properties": {
    "subject": {"type": "string", "maxLength": 140}, "body": {"type": "string", "maxLength": 2500, "minLength": 20},
    "rationale": {"type": "string", "maxLength": 600},
    "references": {"type": "array", "maxItems": 6, "items": {"type": "integer"}}}}

TONE_RULES = {
    "professional": "Polite, precise, businesslike. No slang.",
    "friendly": "Warm and conversational, still concise. One light touch of personality.",
    "direct": "Short sentences, get to the point in the first line, clear ask.",
    "consultative": "Curious and advisory. Ask a question rather than pitch; offer a useful perspective.",
}
LENGTH = {"email": "90-140 words", "linkedin": "under 60 words, no subject", "intro": "2-3 sentences", "followup": "50-80 words, reference the earlier note"}
OPENERS = {"professional": "I'm reaching out after reading about {name}.", "friendly": "Hope your week is going well. I was reading up on {name}.",
           "direct": "I'll keep this short.", "consultative": "I've been looking into how companies like {name} approach this area."}
CLOSERS = {"professional": "If it would be useful, I can share a short overview. Would a brief call next week suit you?",
           "friendly": "Happy to share more if it's useful. Would a quick chat work sometime this week?",
           "direct": "Worth a 15-minute call?", "consultative": "Would it be helpful if I shared how others have approached this?"}


def usable_evidence(prospect):
    f = list(ResearchFinding.objects.filter(prospect=prospect, verification__in=["verified", "partial"]).exclude(classification="hypothesis")
             .select_related("source").order_by("-confidence", "category")[:8])
    s = list(OpportunitySignal.objects.filter(prospect=prospect, verification="verified").select_related("source")[:4])
    return f, s


def template_draft(user, prospect, icp, channel, tone, findings, signals, contact):
    greet = f"Hi {contact.name.split()[0]}," if contact and contact.name else f"Hi {prospect.name} team,"
    opener = OPENERS[tone].format(name=prospect.name)
    ref = None
    if signals:
        ref = ("On your site I read: “" + signals[0].quote[:160].rstrip(". ") + ".”", [])
    elif findings:
        ref = ("On your website I read: “" + findings[0].quote[:160].rstrip(". ") + ".”", [findings[0].id])
    line = ref[0] if ref else f"I found {prospect.name}'s website while researching companies in {prospect.industry or 'your space'}."
    refs = ref[1] if ref else []
    offer = ""
    if icp:
        offer = f"I work with {icp.business_name}, which offers {icp.offering.strip().rstrip('.')[:200]}."
        if icp.problems_solved:
            offer += f" In short: {icp.problems_solved.strip().split('.')[0][:140].rstrip('.')}."
    sign = user.first_name or "Best"
    close = CLOSERS[tone]
    if channel == "followup":
        body = f"{greet}\n\nFollowing up on my earlier note about {icp.business_name if icp else 'our work'}. {close}\n\nBest,\n{sign}"
    elif channel == "intro":
        body = f"{greet} {opener} {offer} {close}"
    elif channel == "linkedin":
        body = f"{greet} {line} {offer[:140]} {close}"
    else:
        body = f"{greet}\n\n{opener} {line}\n\n{offer}\n\n{close}\n\nBest,\n{sign}"
    subject = f"A question for {prospect.name}" if channel in ("email", "followup") else ""
    why = ("Built from a template because no AI model is configured. It quotes only text found on a public page "
           + (f"({(signals[0] if signals else findings[0]).source.url})" if (signals or findings) and (signals[0] if signals else findings[0]).source else "")
           + "; it makes no claim about the company's problems." if (signals or findings) else
           "Built from a template. No verified research exists for this prospect yet, so the message makes no specific claims about the company. Run research for a more relevant draft.")
    return dict(subject=subject, body=re.sub(r"[ \t]+\n", "\n", body).strip(), rationale=why, references=refs, generated_by="template")


def generate_draft(user, prospect, icp, channel="email", tone="professional", save=True, replace=None):
    ex = AgentExecution.objects.create(job=None, prospect=prospect, agent="outreach")
    llm = get_llm(user)
    findings, signals = usable_evidence(prospect)
    contact = ProspectContact.objects.filter(prospect=prospect, verification="listed").exclude(name="").first()
    result, note = None, ""
    if llm:
        ids = {f.id: f for f in findings}
        ctx_lines = [f"#{f.id} [{f.category}] {f.statement} (source: {f.source.url if f.source else 'n/a'})" for f in findings]
        ctx_lines += [f"signal: {s.description} (source: {s.source.url if s.source else 'n/a'})" for s in signals]
        try:
            data = llm.chat_json(
                "You draft a sales outreach message. Rules: use ONLY the verified facts provided; never claim to know the recipient or "
                "their problems; do not invent names, numbers, mutual connections or events; do not promise results; no links. "
                f"Tone: {TONE_RULES[tone]} Channel: {channel}, length {LENGTH[channel]}. In 'references' list the #ids of facts you used. "
                "In 'rationale' explain in one or two sentences why this message is relevant to this company.",
                f"Seller: {user.first_name or 'the sender'} at {icp.business_name if icp else ''}. Offer: {icp.offering if icp else ''}. "
                f"Problems solved: {icp.problems_solved if icp else ''}\nRecipient company: {prospect.name} ({prospect.industry}, {prospect.location})\n"
                f"Named contact: {contact.name + ', ' + contact.role if contact and contact.name else 'none known'}\nVerified facts:\n" + "\n".join(ctx_lines or ["(none)"]),
                DRAFT_SCHEMA, max_tokens=900, temperature=0.5)
            refs = [r for r in data["references"] if r in ids]
            body = data["body"]
            known_emails = set(prospect.contacts.exclude(email="").values_list("email", flat=True))
            if (re.search(r"https?://", body) or any(e not in known_emails for e in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", body))):
                raise ValueError("draft contained links or email addresses that are not in the research")
            result = dict(subject=data.get("subject", "")[:200], body=body, rationale=data["rationale"], references=refs, generated_by="ai")
            ex.used_ai = True
        except Exception as exc:
            note = f" AI generation failed ({exc}); used a template instead."
    if result is None:
        result = template_draft(user, prospect, icp, channel, tone, findings, signals, contact)
    if llm:
        ex.tokens_in, ex.tokens_out = llm.tokens_in, llm.tokens_out
    if not save:
        ex.status, ex.summary, ex.finished_at = "completed", f"Generated preview ({result['generated_by']}).{note}", timezone.now()
        ex.save()
        return result, ex
    if replace is not None:
        from outreach.models import DraftRevision
        DraftRevision.objects.create(draft=replace, subject=replace.subject, body=replace.body, note="Before regenerate")
        for k, v in result.items():
            setattr(replace, k, v)
        replace.tone, replace.channel, replace.status, replace.version = tone, channel, "draft", replace.version + 1
        replace.approved_at = None
        replace.save()
        draft = replace
    else:
        draft = OutreachDraft.objects.create(user=user, prospect=prospect, channel=channel, tone=tone, **result)
    ex.status, ex.finished_at = "completed", timezone.now()
    ex.summary = f"Drafted a {channel} ({tone}) via {result['generated_by']} using {len(result['references'])} cited finding(s).{note}"
    ex.save()
    return draft, ex
