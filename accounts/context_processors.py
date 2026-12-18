from .models import UserNotification

NAV = [
    ("insights:overview", "Home", "house", "overview"),
    ("crm:discover", "Find companies", "search", "discover"),
    ("crm:prospects", "Companies", "building-2", "prospects"),
    ("crm:icp_list", "Your ideal customer", "target", "icp"),
    ("intel:reports", "Reports", "file-search", "reports"),
    ("outreach:studio", "Messages", "send", "outreach"),
    ("insights:activity", "Research activity", "activity", "activity"),
    ("insights:analytics", "Results", "chart-no-axes-combined", "analytics"),
    ("accounts:settings", "Settings", "settings", "settings"),
]


def app_shell(request):
    ctx = {"nav_items": NAV}
    u = getattr(request, "user", None)
    if u is not None and u.is_authenticated:
        qs = UserNotification.objects.filter(user=u)
        ctx["unread_count"] = qs.filter(is_read=False).count()
        ctx["recent_notifications"] = list(qs[:6])
        from intel.models import ResearchJob
        ctx["active_jobs_count"] = ResearchJob.objects.filter(user=u, status__in=["queued", "running"]).count()
        from insights.guidance import workflow
        ctx["flow"] = workflow(u)
        ctx["theme_pref"] = getattr(getattr(u, "profile", None), "theme", "system")
    return ctx
