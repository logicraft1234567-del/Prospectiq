"""Turns raw job errors into plain advice, and works out the person's next step."""
from django.urls import reverse

RULES = [
    (("rate limit", "429"), "We’re busy right now", "Wait a few minutes, then research the company again."),
    (("robots.txt",), "This website doesn’t allow automated reading", "We left it alone. You can add details yourself."),
    (("no search provider", "rejected the api key", "401"), "This feature is unavailable right now", "You can still upload a list or add companies by hand."),
    (("could not read",), "We couldn’t read this website", "Check the web address on the company page, then try again."),
    (("no website",), "This company has no website yet", "Add one on the company page, then research it again."),
    (("unreachable", "could not reach"), "We couldn’t connect", "Please try again in a few minutes."),
    (("worker stopped",), "The research was interrupted", "Press “Try again”. Finished companies are kept."),
]
FALLBACK = ("Something didn’t finish", "What was found is saved. Please try again.")


def _match(line):
    return next(((title, advice) for keys, title, advice in RULES if any(k in line.lower() for k in keys)), FALLBACK)


def friendly(error):
    """One safe sentence for the screen. Never shows provider names, codes or exception text."""
    if not error:
        return ""
    title, advice = _match(error)
    return f"{title}. {advice}"


def explain(error):
    found = dict.fromkeys(_match(l) for l in (error or "").splitlines() if l.strip())
    return [{"title": t, "advice": a} for t, a in found]


def workflow(user):
    from crm.models import ICPProfile, Prospect
    from outreach.models import OutreachDraft
    companies = Prospect.objects.filter(user=user)
    drafts = OutreachDraft.objects.filter(user=user)
    best = companies.filter(last_researched_at__isnull=False).order_by("-score").first()
    steps = [
        ("Your customer", ICPProfile.objects.filter(user=user).exists(), reverse("crm:icp_new"), "Describe your ideal customer"),
        ("Find companies", companies.exists(), reverse("crm:discover"), "Find companies"),
        ("Research", best is not None, reverse("crm:prospects"), "Pick companies to research"),
        ("Write message", drafts.exists(), reverse("crm:prospect_detail", args=[best.pk]) if best else reverse("outreach:studio"), "Review your best match and write to them"),
        ("Send", drafts.filter(status="sent").exists(), reverse("outreach:studio"), "Approve and send your message"),
    ]
    now = next((i for i, s in enumerate(steps) if not s[1]), None)
    return {
        "steps": [{"n": i + 1, "label": s[0], "done": s[1], "now": i == now, "url": s[2]} for i, s in enumerate(steps)],
        "next": {"label": steps[now][3], "url": steps[now][2]} if now is not None else {"label": "Find more companies", "url": reverse("crm:discover")},
    }
