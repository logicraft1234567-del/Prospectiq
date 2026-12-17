import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.conf import settings

from accounts.ratelimit import ratelimit
from intel.models import ResearchJob
from intel.providers import get_search_providers, provider_status
from intel.tasks import create_job, enqueue
from . import csvio
from .forms import ContactForm, ICPForm, ProspectForm, WebDiscoveryForm, WebsiteForm
from .models import (ActivityLog, FollowUp, ICPProfile, Prospect, ProspectContact, ProspectNote, ProspectTag, log)
from .utils import normalize_domain


def owned(model, request, pk):
    return get_object_or_404(model, pk=pk, user=request.user)


# ============ ICP ============
@login_required
def icp_list(request):
    icps = ICPProfile.objects.filter(user=request.user).annotate(n=Count("prospects"))
    return render(request, "crm/icp_list.html", {"icps": icps, "active": "icp"})


@login_required
def icp_edit(request, pk=None):
    obj = owned(ICPProfile, request, pk) if pk else None
    form = ICPForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        icp = form.save(commit=False)
        icp.user = request.user
        first = not ICPProfile.objects.filter(user=request.user).exists()
        icp.is_default = icp.is_default or first
        icp.save()
        messages.success(request, f"“{icp.name}” saved. Discovery and qualification will use it.")
        return redirect("crm:discover") if (first and not pk) else redirect("crm:icp_list")
    groups = [
        ("The basics", ["name", "business_name", "offering", "target_industries", "geographic_market"], True),
        ("More about your customers (optional)", ["customer_type", "business_size", "company_stage", "decision_maker_roles", "revenue_range", "industry"], False),
        ("Problems you solve (optional)", ["problems_solved", "pain_points", "preferred_characteristics", "keywords"], False),
        ("Things to avoid (optional)", ["excluded_industries", "excluded_company_types", "additional_instructions"], False),
    ]
    return render(request, "crm/icp_form.html", {"form": form, "obj": obj, "groups": [(t, [form[f] for f in fs], op) for t, fs, op in groups],
                                                 "weight_fields": [f for f in form if f.name.startswith("w_")], "active": "icp"})


@login_required
@require_POST
def icp_action(request, pk):
    icp = owned(ICPProfile, request, pk)
    action = request.POST.get("action")
    if action == "default":
        ICPProfile.objects.filter(user=request.user).update(is_default=False)
        icp.is_default = True
        icp.save(update_fields=["is_default"])
        messages.success(request, f"“{icp.name}” is now your default profile.")
    elif action == "delete":
        name = icp.name
        icp.delete()
        messages.success(request, f"“{name}” deleted. Prospects found with it were kept.")
    elif action == "duplicate":
        icp.pk, icp.is_default, icp.name = None, False, f"{icp.name} (copy)"
        icp.save()
        messages.success(request, "Profile duplicated.")
    return redirect("crm:icp_list")


# ============ Discover ============
DISCOVER_TABS = [("web", "Search the web"), ("website", "One website"), ("csv", "Upload a list"), ("manual", "Add by hand"), ("saved", "Found earlier")]


@login_required
def discover(request):
    tab = request.GET.get("tab", "web")
    if tab not in dict(DISCOVER_TABS):
        tab = "web"
    user = request.user
    icps = ICPProfile.objects.filter(user=user)
    default_icp = icps.filter(is_default=True).first() or icps.first()
    web_form = WebDiscoveryForm(user=user, initial={"icp": default_icp})
    site_form = WebsiteForm(user=user, initial={"icp": default_icp})
    prospect_form = ProspectForm(user=user)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "web":
            web_form = WebDiscoveryForm(request.POST, user=user)
            tab = "web"
            if web_form.is_valid():
                return _start_discovery(request, web_form)
        elif action == "website":
            site_form = WebsiteForm(request.POST, user=user)
            tab = "website"
            if site_form.is_valid():
                return _start_website(request, site_form)
        elif action == "manual":
            prospect_form = ProspectForm(request.POST, user=user)
            tab = "manual"
            if prospect_form.is_valid():
                p = prospect_form.save(commit=False)
                p.user, p.source = user, Prospect.Source.MANUAL
                p.icp = default_icp
                p.save()
                log(user, "added", f"Added {p.name} manually", p)
                messages.success(request, f"{p.name} added. Open it to run research.")
                return redirect("crm:prospect_detail", pk=p.pk)
    providers = get_search_providers(user)
    saved = Prospect.objects.filter(user=user, source__in=["web", "website"]).order_by("-discovered_at")[:30] if tab == "saved" else []
    return render(request, "crm/discover.html", {
        "tab": tab, "tabs": DISCOVER_TABS, "web_form": web_form, "site_form": site_form, "prospect_form": prospect_form,
        "has_icp": icps.exists(), "has_search": bool(providers), "saved": saved, "active": "discover",
        "providers": [p for p in provider_status(user) if p["name"] != "groq"]})


@ratelimit("job_start", limit=12, window=600, per_user=True)
def _start_discovery(request, form):
    d = form.cleaned_data
    icp = d.pop("icp")
    params = {k: v for k, v in d.items() if v not in ("", None)}
    job, created = create_job(request.user, "discovery", params, icp, title=f"Discover: {params.get('industry') or params.get('keywords') or icp.name}")
    if created:
        enqueue(job)
        messages.success(request, "Discovery started. The agents are working in the background.")
    else:
        messages.info(request, "An identical search is already running — showing its progress.")
    return redirect("insights:job_detail", pk=job.pk)


@ratelimit("job_start", limit=12, window=600, per_user=True)
def _start_website(request, form):
    icp = form.cleaned_data["icp"]
    url = form.cleaned_data["url"]
    job, created = create_job(request.user, "website", {"url": url}, icp, title=f"Website: {normalize_domain(url)}")
    if created:
        enqueue(job)
        messages.success(request, "Website research started.")
    return redirect("insights:job_detail", pk=job.pk)


# ---- CSV import
@login_required
def csv_upload(request):
    if request.method != "POST":
        return redirect("/discover/?tab=csv")
    f = request.FILES.get("file")
    if not f:
        messages.error(request, "Choose a CSV file to upload.")
        return redirect("/discover/?tab=csv")
    if not f.name.lower().endswith(".csv") or f.size > settings.CSV_MAX_BYTES:
        messages.error(request, f"Upload a .csv file smaller than {settings.CSV_MAX_BYTES // 1024 // 1024} MB.")
        return redirect("/discover/?tab=csv")
    try:
        header, data = csvio.read_csv(f.read(), settings.CSV_MAX_ROWS)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("/discover/?tab=csv")
    request.session["csv_import"] = {"header": header, "data": data, "name": f.name}
    return redirect("crm:csv_map")


@login_required
def csv_map(request):
    state = request.session.get("csv_import")
    if not state:
        messages.info(request, "Upload a CSV file first.")
        return redirect("/discover/?tab=csv")
    header, data = state["header"], state["data"]
    mapping = csvio.guess_mapping(header)
    report = None
    if request.method == "POST":
        mapping = {k: int(request.POST[f"map_{k}"]) for k, _ in csvio.FIELDS
                   if request.POST.get(f"map_{k}", "") != "" and request.POST[f"map_{k}"].isdigit() and int(request.POST[f"map_{k}"]) < len(header)}
        if "name" not in mapping:
            messages.error(request, "Map a column to “Company name”.")
        else:
            rows = csvio.validate_rows(request.user, data, mapping)
            if request.POST.get("action") == "import":
                return _csv_import(request, rows, state)
            report = rows
    summary = {s: sum(1 for r in report if r["status"] == s) for s in ("valid", "duplicate", "invalid")} if report else None
    return render(request, "crm/csv_map.html", {
        "header": header, "preview": data[:5], "fields": csvio.FIELDS, "mapping": mapping, "report": report[:200] if report else None,
        "summary": summary, "total": len(data), "filename": state["name"], "active": "discover",
        "field_rows": [(k, label, mapping.get(k)) for k, label in csvio.FIELDS]})


def _csv_import(request, rows, state):
    created, tagged = 0, 0
    icp = ICPProfile.objects.filter(user=request.user, is_default=True).first()
    skipped = [r for r in rows if r["status"] != "valid"]
    with transaction.atomic():
        for r in rows:
            if r["status"] != "valid":
                continue
            rec = r["record"]
            try:
                with transaction.atomic():
                    p = Prospect.objects.create(user=request.user, icp=icp, name=rec["name"][:200], website=rec["website"],
                        industry=rec["industry"][:160], location=rec["location"][:200], description=rec["description"][:2000],
                        employee_range=rec["employee_range"][:80], source=Prospect.Source.CSV)
                    if rec["contact_name"] or rec["contact_email"] or rec["contact_phone"]:
                        ProspectContact.objects.create(prospect=p, name=rec["contact_name"][:160], role=rec["contact_role"][:160],
                            email=rec["contact_email"], phone=rec["contact_phone"][:60], verification="unverified",
                            notes=f"Supplied in your CSV file “{state['name']}”.")
                    for t in [x.strip()[:40] for x in rec["tags"].split(";") if x.strip()]:
                        tag, _ = ProspectTag.objects.get_or_create(user=request.user, name=t)
                        p.tags.add(tag)
                        tagged += 1
                    created += 1
            except IntegrityError:
                r["status"], r["errors"] = "duplicate", ["Already in your prospects"]
                skipped.append(r)
    request.session.pop("csv_import", None)
    log(request.user, "import", f"Imported {created} prospect(s) from {state['name']}")
    from accounts.models import notify
    notify(request.user, "CSV import finished", f"{created} imported, {len(skipped)} skipped.", "success" if created else "warning", "/prospects/")
    return render(request, "crm/csv_result.html", {"created": created, "skipped": skipped[:200], "n_skipped": len(skipped), "active": "discover"})


# ============ Prospects ============
SORTS = {"newest": "-created_at", "oldest": "created_at", "score": "-score", "name": "name", "priority": "priority", "updated": "-updated_at"}
KANBAN_COLS = [Prospect.Status.NEW, Prospect.Status.RESEARCHING, Prospect.Status.QUALIFIED, Prospect.Status.REVIEW,
               Prospect.Status.CONTACTED, Prospect.Status.RESPONDED, Prospect.Status.CONVERTED, Prospect.Status.DISQUALIFIED]


def filtered_prospects(request):
    qs = Prospect.objects.filter(user=request.user).prefetch_related("tags")
    q, status, prio, tag = (request.GET.get(k, "").strip() for k in ("q", "status", "priority", "tag"))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(domain__icontains=q) | Q(industry__icontains=q) | Q(location__icontains=q))
    if status in Prospect.Status.values:
        qs = qs.filter(status=status)
    if prio in Prospect.Priority.values:
        qs = qs.filter(priority=prio)
    if tag:
        qs = qs.filter(tags__name=tag)
    sort = request.GET.get("sort", "newest")
    order = SORTS.get(sort, "-created_at")
    qs = qs.order_by(F_nulls_last(order), "-created_at") if order.endswith("score") else qs.order_by(order)
    return qs.distinct(), {"q": q, "status": status, "priority": prio, "tag": tag, "sort": sort}


def F_nulls_last(order):
    from django.db.models import F
    return F("score").desc(nulls_last=True)


@login_required
def prospects(request):
    qs, filters = filtered_prospects(request)
    view = "kanban" if request.GET.get("view") == "kanban" else "table"
    ctx = {"filters": filters, "view": view, "active": "prospects", "statuses": Prospect.Status.choices, "priorities": Prospect.Priority.choices,
           "tags": ProspectTag.objects.filter(user=request.user), "total": qs.count(),
           "sorts": [("newest", "Newest"), ("score", "Highest score"), ("name", "Name A–Z"), ("updated", "Recently updated"), ("oldest", "Oldest")]}
    if view == "kanban":
        items = list(qs[:400])
        ctx["columns"] = [(s.value, s.label, [p for p in items if p.status == s.value]) for s in KANBAN_COLS]
    else:
        page = Paginator(qs, 20).get_page(request.GET.get("page"))
        params = request.GET.copy()
        params.pop("page", None)
        ctx.update(page=page, qs_no_page=params.urlencode())
    return render(request, "crm/prospects.html", ctx)


@login_required
def prospect_export(request):
    qs, _ = filtered_prospects(request)
    return csvio.csv_response("prospectiq-prospects.csv", csvio.prospect_rows(qs))


DETAIL_TABS = [("overview", "Summary"), ("evidence", "Proof"), ("signals", "Buying signals"), ("contacts", "Contacts"),
               ("outreach", "Messages"), ("notes", "Notes & history")]


@login_required
def prospect_detail(request, pk):
    p = get_object_or_404(Prospect.objects.prefetch_related("tags"), pk=pk, user=request.user)
    tab = request.GET.get("tab", "overview")
    if tab not in dict(DETAIL_TABS):
        tab = "overview"
    qual = p.qualifications.first()
    report = p.reports.first()
    findings = list(p.findings.select_related("source").order_by("category", "-confidence"))
    signals = list(p.signals.select_related("source"))
    ctx = {"p": p, "tab": tab, "tabs": DETAIL_TABS, "qual": qual, "report": report, "findings": findings, "signals": signals,
           "contacts": p.contacts.all(), "sources": p.sources.all(), "notes": p.notes.all(), "drafts": p.drafts.all(),
           "followups": p.followups.filter(user=request.user), "activity": p.activity.all()[:15], "executions": p.executions.select_related("job")[:30],
           "edit_form": ProspectForm(instance=p, user=request.user), "contact_form": ContactForm(), "active": "prospects",
           "statuses": Prospect.Status.choices,
           "counts": {"verified": sum(1 for f in findings if f.verification == "verified"), "unsupported": sum(1 for f in findings if f.verification in ("unsupported", "contradicted")),
                      "total": len(findings)}}
    if qual:
        ctx["breakdown"] = list(qual.breakdown.values())
    return render(request, "crm/prospect_detail.html", ctx)


@login_required
@require_POST
def prospect_action(request, pk):
    p = owned(Prospect, request, pk)
    a = request.POST.get("action")
    back = f"/prospects/{p.pk}/"
    tab = request.POST.get("tab")
    if a == "edit":
        form = ProspectForm(request.POST, instance=p, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Company details saved.")
        else:
            messages.error(request, "; ".join(f"{k}: {' '.join(v)}" for k, v in form.errors.items()))
    elif a == "status":
        if p.set_status(request.POST.get("status", ""), request.user):
            messages.success(request, f"Status changed to {p.get_status_display()}.")
    elif a == "priority" and request.POST.get("priority") in Prospect.Priority.values:
        p.priority = request.POST["priority"]
        p.save(update_fields=["priority", "updated_at"])
        messages.success(request, "Priority updated.")
    elif a == "note":
        body = request.POST.get("body", "").strip()
        if body:
            ProspectNote.objects.create(prospect=p, user=request.user, body=body[:4000])
            messages.success(request, "Note added.")
        tab = "notes"
    elif a == "note_delete":
        ProspectNote.objects.filter(prospect=p, pk=request.POST.get("id")).delete()
        tab = "notes"
    elif a == "tag":
        for name in [t.strip()[:40] for t in request.POST.get("tags", "").split(",") if t.strip()]:
            tag, _ = ProspectTag.objects.get_or_create(user=request.user, name=name)
            p.tags.add(tag)
        messages.success(request, "Tags updated.")
    elif a == "untag":
        tag = ProspectTag.objects.filter(user=request.user, pk=request.POST.get("id")).first()
        if tag:
            p.tags.remove(tag)
    elif a == "contact":
        form = ContactForm(request.POST)
        if form.is_valid():
            c = form.save(commit=False)
            c.prospect, c.verification = p, "unverified"
            c.notes = c.notes or "Added by you. Not verified by ProspectIQ."
            c.save()
            messages.success(request, "Contact saved as unverified.")
        else:
            messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
        tab = "contacts"
    elif a == "contact_delete":
        ProspectContact.objects.filter(prospect=p, pk=request.POST.get("id")).delete()
        tab = "contacts"
    elif a == "followup":
        try:
            due = timezone.datetime.fromisoformat(request.POST["due"]).date()
            FollowUp.objects.create(user=request.user, prospect=p, due_date=due, note=request.POST.get("note", "")[:300])
            messages.success(request, "Follow-up reminder set.")
        except (KeyError, ValueError):
            messages.error(request, "Choose a valid date for the reminder.")
        tab = "notes"
    elif a == "followup_done":
        FollowUp.objects.filter(user=request.user, prospect=p, pk=request.POST.get("id")).update(done=True)
        tab = "notes"
    elif a == "research":
        return _research_prospects(request, [p])
    elif a == "delete":
        name = p.name
        p.delete()
        messages.success(request, f"{name} was removed.")
        return redirect("crm:prospects")
    return redirect(back + (f"?tab={tab}" if tab else ""))


def _research_prospects(request, plist):
    plist = [p for p in plist if p.website]
    if not plist:
        messages.error(request, "None of the selected prospects has a website to research. Add one first.")
        return redirect(request.META.get("HTTP_REFERER") or "crm:prospects")
    ids = sorted(p.id for p in plist)
    icp = plist[0].icp or ICPProfile.objects.filter(user=request.user, is_default=True).first()
    job, created = create_job(request.user, "research", {"prospect_ids": ids}, icp,
                              title=f"Research: {plist[0].name}" + (f" +{len(ids) - 1} more" if len(ids) > 1 else ""))
    if created:
        Prospect.objects.filter(id__in=ids).update(research_state="queued")
        enqueue(job)
        messages.success(request, "Research queued.")
    else:
        messages.info(request, "Research for these prospects is already in progress.")
    return redirect("insights:job_detail", pk=job.pk)


@login_required
@require_POST
def bulk_action(request):
    ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
    qs = Prospect.objects.filter(user=request.user, id__in=ids)
    n = qs.count()
    if not n:
        messages.error(request, "Select at least one prospect first.")
        return redirect(request.META.get("HTTP_REFERER") or "crm:prospects")
    a = request.POST.get("action")
    if a == "tag":
        names = [t.strip()[:40] for t in request.POST.get("tags", "").split(",") if t.strip()]
        if not names:
            messages.error(request, "Enter a tag name.")
        for name in names:
            tag, _ = ProspectTag.objects.get_or_create(user=request.user, name=name)
            for p in qs:
                p.tags.add(tag)
        if names:
            messages.success(request, f"Tagged {n} prospect(s).")
    elif a == "status" and request.POST.get("status") in Prospect.Status.values:
        for p in qs:
            p.set_status(request.POST["status"], request.user)
        messages.success(request, f"Updated {n} prospect(s).")
    elif a == "delete":
        qs.delete()
        messages.success(request, f"Removed {n} prospect(s).")
    elif a == "research":
        return _research_prospects(request, list(qs))
    elif a == "export":
        return csvio.csv_response("prospectiq-selected.csv", csvio.prospect_rows(qs))
    return redirect(request.META.get("HTTP_REFERER") or "crm:prospects")


@login_required
@require_POST
def kanban_move(request):
    """JSON endpoint for drag-and-drop on the board."""
    try:
        data = json.loads(request.body)
        p = Prospect.objects.get(pk=int(data["id"]), user=request.user)
    except (ValueError, KeyError, Prospect.DoesNotExist):
        return JsonResponse({"error": "Prospect not found."}, status=404)
    new = data.get("status")
    if new not in Prospect.Status.values:
        return JsonResponse({"error": "Unknown status."}, status=400)
    p.set_status(new, request.user)
    return JsonResponse({"ok": True, "status": p.status, "label": p.get_status_display()})
