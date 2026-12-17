from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.ratelimit import ratelimit
from crm.models import FollowUp, ICPProfile, Prospect, log
from intel.agents.outreach_agent import generate_draft
from intel.llm import get_llm
from .models import DraftRevision, OutreachDraft


@login_required
def studio(request):
    user = request.user
    status = request.GET.get("status", "")
    drafts = OutreachDraft.objects.filter(user=user).select_related("prospect")
    if status in OutreachDraft.Status.values:
        drafts = drafts.filter(status=status)
    prospect_id = request.GET.get("prospect")
    if prospect_id and prospect_id.isdigit():
        drafts = drafts.filter(prospect_id=prospect_id)
    selected = None
    if request.GET.get("draft", "").isdigit():
        selected = OutreachDraft.objects.filter(user=user, pk=request.GET["draft"]).select_related("prospect").first()
    selected = selected or drafts.first()
    ctx = {"drafts": drafts[:60], "selected": selected, "status": status, "active": "outreach",
           "prospects": Prospect.objects.filter(user=user).order_by("name"),
           "channels": OutreachDraft.Channel.choices, "tones": OutreachDraft.Tone.choices,
           "statuses": OutreachDraft.Status.choices, "ai_ready": bool(get_llm(user)),
           "preselect": prospect_id if prospect_id and prospect_id.isdigit() else ""}
    if selected:
        ctx["revisions"] = selected.revisions.all()[:8]
        ctx["cited"] = selected.prospect.findings.filter(id__in=selected.references).select_related("source")
        ctx["followups"] = FollowUp.objects.filter(user=user, prospect=selected.prospect, done=False)
    return render(request, "outreach/studio.html", ctx)


def _icp_for(user, prospect):
    return prospect.icp or ICPProfile.objects.filter(user=user, is_default=True).first() or ICPProfile.objects.filter(user=user).first()


@login_required
@require_POST
@ratelimit("draft_gen", limit=30, window=600, per_user=True)
def generate(request):
    prospect = get_object_or_404(Prospect, pk=request.POST.get("prospect"), user=request.user)
    channel = request.POST.get("channel", "email")
    tone = request.POST.get("tone", "professional")
    if channel not in OutreachDraft.Channel.values or tone not in OutreachDraft.Tone.values:
        messages.error(request, "Pick a valid channel and tone.")
        return redirect("outreach:studio")
    draft, ex = generate_draft(request.user, prospect, _icp_for(request.user, prospect), channel, tone)
    msg = "Draft created. Review and edit it before using it." if draft.generated_by == "ai" else \
        "Template draft created (no AI model configured or the model failed). Review and edit it."
    messages.success(request, msg)
    log(request.user, "draft", f"Drafted {draft.get_channel_display().lower()} for {prospect.name}", prospect)
    return redirect(f"/outreach/?draft={draft.pk}")


@login_required
@require_POST
def draft_action(request, pk):
    d = get_object_or_404(OutreachDraft.objects.select_related("prospect"), pk=pk, user=request.user)
    a = request.POST.get("action")
    back = f"/outreach/?draft={d.pk}"
    if a == "save":
        body = request.POST.get("body", "").strip()
        if not body:
            messages.error(request, "The message body cannot be empty.")
            return redirect(back)
        if body != d.body or request.POST.get("subject", "") != d.subject:
            DraftRevision.objects.create(draft=d, subject=d.subject, body=d.body, note="Before edit")
            d.subject, d.body = request.POST.get("subject", "")[:200], body
            d.version += 1
            if d.status != "draft":
                d.status, d.approved_at = "draft", None  # edits require re-approval
                messages.info(request, "Editing resets approval — approve again when you are happy with the text.")
            d.save()
        messages.success(request, "Draft saved.")
    elif a == "tone":
        t = request.POST.get("tone")
        if t in OutreachDraft.Tone.values and request.POST.get("channel") in OutreachDraft.Channel.values:
            generate_draft(request.user, d.prospect, _icp_for(request.user, d.prospect), request.POST["channel"], t, replace=d)
            messages.success(request, f"Regenerated in a {t} tone. The previous text is in message history.")
    elif a == "approve":
        d.status, d.approved_at = "approved", timezone.now()
        d.save()
        messages.success(request, "Approved. ProspectIQ never sends messages — copy it and send it yourself.")
    elif a == "unapprove":
        d.status, d.approved_at = "draft", None
        d.save()
    elif a == "sent":
        if d.status != "approved":
            messages.error(request, "Approve the draft before marking it as sent.")
            return redirect(back)
        d.status, d.sent_at = "sent", timezone.now()
        d.save()
        if request.POST.get("set_contacted") == "on" and d.prospect.status in ("new", "researching", "qualified", "review"):
            d.prospect.set_status("contacted", request.user)
        log(request.user, "sent_manually", f"Marked message to {d.prospect.name} as sent", d.prospect)
        messages.success(request, "Marked as sent. Add a follow-up reminder below if you like.")
    elif a == "followup":
        try:
            due = timezone.datetime.fromisoformat(request.POST["due"]).date()
            FollowUp.objects.create(user=request.user, prospect=d.prospect, due_date=due, note=request.POST.get("note", "Follow up on outreach")[:300])
            messages.success(request, "Follow-up reminder set.")
        except (KeyError, ValueError):
            messages.error(request, "Choose a valid date.")
    elif a == "followup_done":
        FollowUp.objects.filter(user=request.user, pk=request.POST.get("id")).update(done=True)
    elif a == "delete":
        d.delete()
        messages.success(request, "Draft deleted.")
        return redirect("outreach:studio")
    return redirect(back)
