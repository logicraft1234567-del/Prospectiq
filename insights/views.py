import csv
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.ratelimit import ratelimit
from crm.csvio import csv_response
from crm.models import ActivityLog, FollowUp, Prospect
from intel.models import AgentExecution, ResearchJob
from intel.tasks import enqueue, recover_stale, retry
from outreach.models import OutreachDraft

AGENT_LABELS = {"discovery": "Finding companies", "research": "Reading their website", "qualification": "Scoring the fit", "opportunity": "Spotting buying signals",
                "contact": "Finding public contacts", "verification": "Fact-checking", "outreach": "Writing a message", "orchestrator": "Coordinating"}
from .guidance import explain


def next_step(u):
    """One plain-language instruction, derived from the user's real data."""
    P = Prospect.objects.filter(user=u)
    drafts = OutreachDraft.objects.filter(user=u)
    if not u.icps.exists():
        return {"icon": "target", "title": "Start by describing who you want as customers", "text": "It takes about two minutes. Everything else, from the search to the scoring, builds on it.", "cta": "Describe your ideal customer", "url": "/icp/new/"}
    if not P.exists():
        return {"icon": "search", "title": "Find your first companies", "text": "Search the web, upload a list, or paste one company's website. Nothing is made up: every company comes from a real source.", "cta": "Find companies", "url": "/discover/"}
    n = P.filter(research_state="none").exclude(website="").count()
    if n:
        return {"icon": "microscope", "title": f"Research {n} compan{'y' if n == 1 else 'ies'} you haven't looked into yet", "text": "ProspectIQ reads their public website, checks every claim against the page, and scores how well they fit.", "cta": "Choose companies to research", "url": "/prospects/?status=new"}
    n = P.filter(status="review").count()
    if n:
        return {"icon": "eye", "title": f"{n} compan{'y needs' if n == 1 else 'ies need'} your review", "text": "The research is done, but the result was unclear. Take a look and decide.", "cta": "Review them", "url": "/prospects/?status=review"}
    n = P.filter(status="qualified").exclude(drafts__isnull=False).count()
    if n:
        return {"icon": "send", "title": f"Write a message to {n} good-fit compan{'y' if n == 1 else 'ies'}", "text": "Drafts use only facts that were confirmed on their website. You edit, approve and send them yourself.", "cta": "Write messages", "url": "/outreach/"}
    n = drafts.filter(status="draft").count()
    if n:
        return {"icon": "pen-line", "title": f"{n} draft message{'s' if n != 1 else ''} waiting for your approval", "text": "Read, edit, approve, then copy and send from your own inbox.", "cta": "Review drafts", "url": "/outreach/?status=draft"}
    return {"icon": "check-check", "title": "You're all caught up", "text": "Find more companies to keep your pipeline full.", "cta": "Find companies", "url": "/discover/"}


@login_required
def overview(request):
    u = request.user
    P = Prospect.objects.filter(user=u)
    total = P.count()
    ctx = {"active": "overview", "total": total}
    if total:
        bands = {"high": P.filter(score__gte=70).count(), "medium": P.filter(score__gte=50, score__lt=70).count(),
                 "low": P.filter(score__lt=50).count(), "unscored": P.filter(score__isnull=True).count()}
        ctx.update(
            qualified=P.filter(status="qualified").count(),
            high_priority=P.filter(score__gte=70).exclude(status="disqualified").count(),
            researched=P.filter(research_state="done").count(),
            drafts=OutreachDraft.objects.filter(user=u).count(),
            awaiting=P.filter(status="review").count(),
            bands=bands,
            sources=list(P.values("source").annotate(n=Count("id")).order_by("-n")),
            top=P.filter(score__isnull=False).exclude(status="disqualified").order_by("-score")[:5],
            recent_jobs=ResearchJob.objects.filter(user=u)[:5],
            agent_stats=[{"agent": AGENT_LABELS.get(r["agent"], r["agent"]), "n": r["n"], "failed": r["failed"] or 0}
                         for r in AgentExecution.objects.filter(job__user=u).values("agent").annotate(
                             n=Count("id"), failed=Count("id", filter=__import__("django.db.models", fromlist=["Q"]).Q(status="failed")))],
            due=FollowUp.objects.filter(user=u, done=False, due_date__lte=date.today() + timedelta(days=3)).select_related("prospect")[:5],
        )
        src_labels = dict(Prospect.Source.choices)
        import json
        ctx["source_json"] = json.dumps({"labels": [src_labels.get(s["source"], s["source"]) for s in ctx["sources"]], "values": [s["n"] for s in ctx["sources"]]})
    ctx["has_icp"] = u.icps.exists()
    ctx["next"] = next_step(u)
    has_drafts = OutreachDraft.objects.filter(user=u).exists()
    ctx["steps"] = [("Describe your ideal customer", "Who you sell to", "/icp/", ctx["has_icp"]), ("Find companies", "From the web, a list or by hand", "/discover/", bool(total)),
                    ("Review and write", "Check the fit, send a message", "/prospects/", has_drafts)]
    ctx["current_step"] = next((i for i, st in enumerate(ctx["steps"]) if not st[3]), 3)
    ctx["active_jobs"] = ResearchJob.objects.filter(user=u, status__in=["queued", "running"]).count()
    return render(request, "insights/overview.html", ctx)


# ---------------- Activity center ----------------
@login_required
def activity(request):
    recover_stale(request.user)
    jobs = ResearchJob.objects.filter(user=request.user)
    status = request.GET.get("status", "")
    if status in ResearchJob.Status.values:
        jobs = jobs.filter(status=status)
    from django.core.paginator import Paginator
    page = Paginator(jobs, 15).get_page(request.GET.get("page"))
    solo = AgentExecution.objects.filter(prospect__user=request.user, job__isnull=True).select_related("prospect")[:8]
    tokens = ResearchJob.objects.filter(user=request.user).aggregate(i=Sum("tokens_in"), o=Sum("tokens_out"))
    return render(request, "insights/activity.html", {"page": page, "status": status, "statuses": ResearchJob.Status.choices, "solo": solo,
                                                       "tokens": tokens, "active": "activity", "any_active": jobs.filter(status__in=["queued", "running"]).exists()})


def _problem_text(job):
    """The specific step errors say more than the job's summary line."""
    steps = [e for e in job.executions.values_list("error", flat=True) if e]
    notes = [l for l in (job.error or "").splitlines() if not steps or "agents failed" not in l]
    return "\n".join(steps + notes)


def _job_payload(job):
    from .guidance import friendly
    ex = list(job.executions.select_related("prospect"))
    return {
        "id": job.id, "status": job.status, "status_label": job.get_status_display(), "progress": job.progress,
        "step": "Stopped before finishing" if job.status == "failed" else job.current_step, "error": friendly(job.error), "active": job.active, "duration": job.duration_seconds,
        "tokens_in": job.tokens_in, "tokens_out": job.tokens_out,
        "executions": [{"id": e.id, "agent": AGENT_LABELS.get(e.agent, e.agent), "key": e.agent, "status": e.status,
                        "status_label": e.get_status_display(), "summary": e.summary, "error": friendly(e.error), "attempts": e.attempts,
                        "prospect": e.prospect.name if e.prospect else "", "prospect_id": e.prospect_id, "ai": e.used_ai,
                        "ms": e.duration_ms, "tokens": e.tokens_in + e.tokens_out,
                        "started": timezone.localtime(e.started_at).strftime("%H:%M:%S")} for e in ex]}


@login_required
def job_detail(request, pk):
    job = get_object_or_404(ResearchJob, pk=pk, user=request.user)
    recover_stale(request.user)
    job.refresh_from_db()
    return render(request, "insights/job_detail.html", {"job": job, "payload": _job_payload(job), "problems": explain(_problem_text(job)), "active": "activity"})


@login_required
def job_status(request, pk):
    job = get_object_or_404(ResearchJob, pk=pk, user=request.user)
    return JsonResponse(_job_payload(job))


@login_required
@require_POST
def job_action(request, pk):
    job = get_object_or_404(ResearchJob, pk=pk, user=request.user)
    a = request.POST.get("action")
    if a == "retry":
        if retry(job):
            messages.success(request, "Retry started. Finished prospects are skipped, so nothing is duplicated.")
        else:
            messages.error(request, "Only failed, cancelled or needs-review jobs can be retried.")
    elif a == "cancel" and job.active:
        ResearchJob.objects.filter(pk=job.pk).update(status="cancelled", finished_at=timezone.now(), current_step="Cancelled by you")
        messages.success(request, "Job cancelled. Work already saved was kept.")
    return redirect("insights:job_detail", pk=job.pk)


# ---------------- Analytics ----------------
def _range(request):
    today = timezone.localdate()
    try:
        start = date.fromisoformat(request.GET.get("from", "")) if request.GET.get("from") else today - timedelta(days=29)
        end = date.fromisoformat(request.GET.get("to", "")) if request.GET.get("to") else today
    except ValueError:
        start, end = today - timedelta(days=29), today
    if start > end:
        start, end = end, start
    if (end - start).days > 366:
        start = end - timedelta(days=366)
    return start, end


def _days(start, end):
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def analytics_payload(user, start, end):
    tz = timezone.get_current_timezone()
    s = timezone.make_aware(timezone.datetime.combine(start, timezone.datetime.min.time()), tz)
    e = timezone.make_aware(timezone.datetime.combine(end + timedelta(days=1), timezone.datetime.min.time()), tz)
    P = Prospect.objects.filter(user=user, discovered_at__gte=s, discovered_at__lt=e)
    days = _days(start, end)
    per_day = {r["d"]: r["n"] for r in P.annotate(d=TruncDate("discovered_at")).values("d").annotate(n=Count("id"))}
    drafts = OutreachDraft.objects.filter(user=user, created_at__gte=s, created_at__lt=e)
    d_day = {r["d"]: r["n"] for r in drafts.annotate(d=TruncDate("created_at")).values("d").annotate(n=Count("id"))}

    def top(field, n=8):
        rows = [(r[field] or "Unspecified", r["n"]) for r in P.values(field).annotate(n=Count("id")).order_by("-n")[:n]]
        return {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]}

    status_counts = {r["status"]: r["n"] for r in P.values("status").annotate(n=Count("id"))}
    contacted_plus = sum(status_counts.get(k, 0) for k in ("contacted", "responded", "converted"))
    responded_plus = sum(status_counts.get(k, 0) for k in ("responded", "converted"))
    jobs = ResearchJob.objects.filter(user=user, created_at__gte=s, created_at__lt=e)
    return {
        "range": {"from": start.isoformat(), "to": end.isoformat()}, "total": P.count(),
        "discovery": {"labels": [d.strftime("%b %d") for d in days], "values": [per_day.get(d, 0) for d in days]},
        "qualification": {"labels": ["Strong (70+)", "Possible (50–69)", "Weak (<50)", "Not scored"],
                          "values": [P.filter(score__gte=70).count(), P.filter(score__gte=50, score__lt=70).count(),
                                     P.filter(score__lt=50).count(), P.filter(score__isnull=True).count()]},
        "industry": top("industry"), "location": top("location"),
        "pipeline": {"labels": [l for _, l in Prospect.Status.choices], "values": [status_counts.get(v, 0) for v, _ in Prospect.Status.choices]},
        "research": {"labels": ["Researched", "Not yet researched", "Research failed"],
                     "values": [P.filter(research_state="done").count(), P.filter(research_state__in=["none", "queued", "running"]).count(), P.filter(research_state="failed").count()],
                     "jobs": {k: jobs.filter(status=k).count() for k in ("completed", "review", "failed", "running", "queued")}},
        "outreach": {"labels": [d.strftime("%b %d") for d in days], "values": [d_day.get(d, 0) for d in days],
                     "by_status": {k: drafts.filter(status=k).count() for k in ("draft", "approved", "sent")}},
        "conversion": {"contacted": contacted_plus, "responded": responded_plus, "converted": status_counts.get("converted", 0),
                       "response_rate": round(100 * responded_plus / contacted_plus, 1) if contacted_plus else None,
                       "conversion_rate": round(100 * status_counts.get("converted", 0) / contacted_plus, 1) if contacted_plus else None},
    }


@login_required
def analytics(request):
    start, end = _range(request)
    import json
    data = analytics_payload(request.user, start, end)
    rows = lambda blk: list(zip(blk["labels"], blk["values"]))
    return render(request, "insights/analytics.html", {"data": data, "data_json": json.dumps(data), "start": start, "end": end, "active": "analytics",
                                                       "disc_rows": rows(data["discovery"]), "out_rows": rows(data["outreach"]), "qual_rows": rows(data["qualification"]),
                                                       "pipe_rows": rows(data["pipeline"]), "ind_rows": rows(data["industry"]), "loc_rows": rows(data["location"]), "res_rows": rows(data["research"]),
                                                       "presets": [(7, "7 days"), (30, "30 days"), (90, "90 days")]})


@login_required
def analytics_json(request):
    start, end = _range(request)
    return JsonResponse(analytics_payload(request.user, start, end))


@login_required
def analytics_export(request):
    start, end = _range(request)
    d = analytics_payload(request.user, start, end)
    rows = [["ProspectIQ analytics", f"{start} to {end}"], [], ["Date", "Prospects discovered", "Outreach drafts created"]]
    rows += [[l, a, b] for l, a, b in zip(d["discovery"]["labels"], d["discovery"]["values"], d["outreach"]["values"])]
    rows += [[], ["Pipeline stage", "Prospects"]] + [[l, v] for l, v in zip(d["pipeline"]["labels"], d["pipeline"]["values"])]
    rows += [[], ["Qualification band", "Prospects"]] + [[l, v] for l, v in zip(d["qualification"]["labels"], d["qualification"]["values"])]
    rows += [[], ["Industry", "Prospects"]] + [[l, v] for l, v in zip(d["industry"]["labels"], d["industry"]["values"])]
    rows += [[], ["Location", "Prospects"]] + [[l, v] for l, v in zip(d["location"]["labels"], d["location"]["values"])]
    c = d["conversion"]
    rows += [[], ["User-recorded outcomes", "Count"], ["Contacted (incl. later stages)", c["contacted"]], ["Responded (incl. converted)", c["responded"]], ["Converted", c["converted"]]]
    return csv_response(f"prospectiq-analytics-{start}-{end}.csv", rows)
