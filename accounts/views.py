import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST

from .forms import DeleteAccountForm, ProfileForm, RegisterForm
from .models import IntegrationConfiguration, UserNotification, notify
from .ratelimit import ratelimit


@method_decorator(ratelimit("login", limit=10, window=300), name="post")
class SignInView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True


@ratelimit("register", limit=8, window=3600)
def register(request):
    if request.user.is_authenticated:
        return redirect("insights:overview")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        notify(user, "Welcome to ProspectIQ", "Start by describing your ideal customer.", "success", "/icp/new/")
        messages.success(request, "Account created. Describe your ideal customer to begin.")
        return redirect("crm:icp_new")
    return render(request, "accounts/register.html", {"form": form})


@require_POST
def sign_out(request):
    logout(request)
    messages.success(request, "You have been signed out.")
    return redirect("landing:home")


SETTINGS_TABS = [("profile", "Profile"), ("appearance", "Appearance"), ("security", "Security"),
                 ("data", "Data export"), ("delete", "Delete account")]


@login_required
def settings_view(request):
    tab = request.GET.get("tab", "profile")
    if tab not in dict(SETTINGS_TABS):
        tab = "profile"
    profile = request.user.profile
    ctx = {"tab": tab, "tabs": SETTINGS_TABS, "active": "settings"}
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "profile":
            form = ProfileForm(request.POST, instance=profile, user=request.user)
            if form.is_valid():
                form.save()
                messages.success(request, "Profile saved.")
                return redirect("/settings/?tab=profile")
            ctx["profile_form"] = form
        elif action == "theme":
            theme = request.POST.get("theme")
            if theme in ("system", "light", "dark"):
                profile.theme = theme
                profile.save(update_fields=["theme"])
                messages.success(request, f"Theme set to {profile.get_theme_display().lower()}.")
            return redirect("/settings/?tab=appearance")
        elif action == "password":
            form = PasswordChangeForm(request.user, request.POST)
            if form.is_valid():
                user = form.save()
                update_session_auth_hash(request, user)
                messages.success(request, "Password changed. Other sessions stay signed in until they expire.")
                return redirect("/settings/?tab=security")
            ctx["password_form"] = form
        elif action == "delete":
            form = DeleteAccountForm(request.POST, user=request.user)
            if form.is_valid():
                user = request.user
                logout(request)
                user.delete()
                messages.success(request, "Your account and all its data were deleted.")
                return redirect("landing:home")
            ctx["delete_form"] = form
    ctx.setdefault("profile_form", ProfileForm(instance=profile, user=request.user))
    ctx.setdefault("password_form", PasswordChangeForm(request.user))
    ctx.setdefault("delete_form", DeleteAccountForm(user=request.user))
    return render(request, "accounts/settings.html", ctx)


@login_required
def export_data(request):
    """Full JSON export of the current user's own records."""
    from crm.models import ICPProfile, Prospect
    from outreach.models import OutreachDraft

    u = request.user
    data = {
        "exported_at": timezone.now().isoformat(),
        "account": {"email": u.email, "name": u.first_name},
        "icp_profiles": list(ICPProfile.objects.filter(user=u).values()),
        "prospects": [],
        "outreach_drafts": list(OutreachDraft.objects.filter(user=u).values(
            "id", "prospect_id", "channel", "tone", "subject", "body", "status", "created_at")),
    }
    for p in Prospect.objects.filter(user=u).prefetch_related("contacts", "notes", "tags", "findings", "sources"):
        data["prospects"].append({
            "name": p.name, "website": p.website, "industry": p.industry, "location": p.location,
            "status": p.status, "priority": p.priority, "score": p.score, "source": p.source,
            "tags": [t.name for t in p.tags.all()],
            "contacts": [{"name": c.name, "role": c.role, "email": c.email, "phone": c.phone,
                          "source_url": c.source_url} for c in p.contacts.all()],
            "notes": [n.body for n in p.notes.all()],
            "findings": [{"statement": f.statement, "classification": f.classification,
                          "verification": f.verification, "source_url": f.source.url if f.source else ""}
                         for f in p.findings.all()],
        })
    resp = HttpResponse(json.dumps(data, indent=2, default=str), content_type="application/json")
    resp["Content-Disposition"] = 'attachment; filename="prospectiq-export.json"'
    return resp


# ---------------- Notifications ----------------
@login_required
@require_POST
def notifications_read(request):
    UserNotification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    if request.headers.get("x-requested-with") == "fetch":
        return JsonResponse({"ok": True})
    return redirect(request.POST.get("next") or "insights:overview")
