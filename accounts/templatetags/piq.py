from django import template
from django.utils import timezone
from django.utils.safestring import mark_safe

register = template.Library()

CLASS = {"verified_fact": ("b-fact", "badge-check", "Confirmed on their site"), "inference": ("b-inference", "git-branch", "Likely, reasoned from evidence"),
         "hypothesis": ("b-hypothesis", "circle-help", "Unconfirmed guess")}
VERIF = {"verified": ("b-ok", "check", "Checked against the page"), "partial": ("b-warn", "alert-triangle", "Only partly matches"),
         "unsupported": ("b-danger", "x", "Not found on the page"), "contradicted": ("b-danger", "git-compare", "Sources disagree"),
         "unchecked": ("b-neutral", "clock", "Not checked yet")}
STATUS = {"new": "b-neutral", "researching": "b-info", "qualified": "b-ok", "review": "b-warn", "contacted": "b-info", "responded": "b-ok",
          "converted": "b-ok", "disqualified": "b-danger", "queued": "b-neutral", "running": "b-info", "completed": "b-ok", "failed": "b-danger",
          "cancelled": "b-neutral", "skipped": "b-neutral", "draft": "b-neutral", "approved": "b-ok", "sent": "b-info"}


def _badge(cls, icon, label):
    return mark_safe(f'<span class="badge {cls}"><i data-lucide="{icon}"></i>{label}</span>')


@register.filter
def classification_badge(value):
    c = CLASS.get(value, ("b-neutral", "circle", value))
    return _badge(*c)


@register.filter
def verification_badge(value):
    return _badge(*VERIF.get(value, ("b-neutral", "circle", value)))


@register.filter
def status_class(value):
    return STATUS.get(value, "b-neutral")


@register.filter
def confidence_badge(value):
    cls = {"high": "b-ok", "medium": "b-info", "low": "b-warn"}.get(value, "b-neutral")
    return mark_safe(f'<span class="badge {cls}">Confidence: {(value or "unknown").title()}</span>')


@register.filter
def pubdate(d):
    return d.strftime("%b %d, %Y") if d else "Publication date unavailable"


@register.filter
def or_not_found(v):
    return v if v else mark_safe('<span class="faint">Not found</span>')


@register.filter
def get_item(d, key):
    return d.get(key) if hasattr(d, "get") else None


@register.filter
def short_ms(ms):
    if ms is None:
        return "—"
    return f"{ms}ms" if ms < 1000 else f"{ms / 1000:.1f}s"


@register.filter
def duration(sec):
    sec = int(sec or 0)
    return f"{sec}s" if sec < 60 else f"{sec // 60}m {sec % 60}s"


@register.simple_tag
def score_ring(score, size=64):
    if score is None:
        return mark_safe(f'<div class="score-ring score-unscored" style="--s:{size}px" title="Not scored yet"><span class="faint">–</span></div>')
    band = "high" if score >= 70 else "medium" if score >= 50 else "low"
    return mark_safe(f'<div class="score-ring score-{band}" style="--p:{score};--s:{size}px" role="img" aria-label="Qualification score {score} out of 100"><span>{score}</span></div>')
