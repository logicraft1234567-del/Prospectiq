from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render

from crm.models import Prospect


@login_required
def reports(request):
    """Intelligence Reports: every prospect that has been researched, with its latest brief."""
    qs = Prospect.objects.filter(user=request.user, reports__isnull=False).distinct().prefetch_related("reports", "findings", "signals")
    band = request.GET.get("band", "")
    if band == "high":
        qs = qs.filter(score__gte=70)
    elif band == "medium":
        qs = qs.filter(score__gte=50, score__lt=70)
    elif band == "low":
        qs = qs.filter(score__lt=50)
    qs = qs.order_by("-last_researched_at")
    page = Paginator(qs, 12).get_page(request.GET.get("page"))
    rows = []
    for p in page:
        rep = sorted(p.reports.all(), key=lambda r: r.created_at, reverse=True)[0]
        f = list(p.findings.all())
        rows.append({"p": p, "report": rep, "verified": sum(1 for x in f if x.verification == "verified"), "total": len(f), "signals": len(p.signals.all())})
    return render(request, "intel/reports.html", {"rows": rows, "page": page, "band": band, "active": "reports"})
