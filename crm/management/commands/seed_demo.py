"""Create a clearly-labelled SAMPLE workspace so you can explore the UI without API keys.

The research pipeline is the real one; only the *web fetch* is replaced by bundled sample HTML for fictional
companies on reserved .test domains. Nothing is sent anywhere. Run: python manage.py seed_demo
"""
from unittest import mock

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from crm.models import ICPProfile, Prospect, ProspectTag
from intel.models import ResearchJob
from intel.orchestrator import run_job
from intel.agents.outreach_agent import generate_draft

SITES = {
    "northwind.test": ("Northwind Logistics", "Freight", "Leeds, United Kingdom", """<html><head><title>Northwind Logistics | Freight software</title>
<meta name="description" content="Northwind Logistics builds freight management software for regional carriers."></head><body>
<h1>Freight management for regional carriers</h1><h2>Dispatch automation that saves hours every week</h2>
<p>We are hiring dispatchers and two engineers for our Leeds office. Founded in 2012 in Leeds, United Kingdom. Manual invoicing and slow dispatch hold carriers back.</p>
<a href="/contact">Contact</a><a href="mailto:hello@northwind.test">Email us</a><a href="https://www.linkedin.com/company/northwind-sample">LinkedIn</a></body></html>""",
                       "<html><body><p>Reach sales at sales@northwind.test. We serve carriers across the United Kingdom.</p></body></html>"),
    "harborpine.test": ("Harbor & Pine Freight", "Logistics", "Bristol, United Kingdom", """<html><head><title>Harbor & Pine Freight</title>
<meta name="description" content="Harbor & Pine moves pallets and containers for UK retailers."></head><body><h1>Pallet and container logistics</h1>
<p>We announced a new warehouse in Bristol this spring. Our team handles invoicing by hand today.</p><a href="mailto:ops@harborpine.test">ops@harborpine.test</a></body></html>""", ""),
}


class Command(BaseCommand):
    help = "Create a sample workspace (user demo@prospectiq.test)."

    def add_arguments(self, parser):
        parser.add_argument("--password", default="demo-password-123")

    def handle(self, *args, **opts):
        user, created = User.objects.get_or_create(username="demo@prospectiq.test", defaults={"email": "demo@prospectiq.test", "first_name": "Demo"})
        user.set_password(opts["password"]); user.save()
        if Prospect.objects.filter(user=user).exists():
            self.stdout.write("Sample workspace already exists."); return
        icp = ICPProfile.objects.create(user=user, name="UK freight carriers", business_name="RouteAI", is_default=True,
            offering="Dispatch automation software that schedules loads and drivers for regional carriers.", industry="Logistics software",
            target_industries="freight, logistics, haulage", geographic_market="United Kingdom", customer_type="carriers",
            decision_maker_roles="Head of Operations, Founder", pain_points="manual invoicing, slow dispatch",
            problems_solved="Cuts manual invoicing and dispatch time", preferred_characteristics="regional")
        pages = {}
        for dom, (name, ind, loc, home, contact) in SITES.items():
            Prospect.objects.create(user=user, icp=icp, name=name, website=f"https://{dom}", industry=ind, location=loc, source="manual")
            pages[f"https://{dom}"] = home; pages[f"https://{dom}/contact"] = contact
        for name, dom, ind in [("Ledger Carriers", "ledger.test", "Freight"), ("Meridian Haulage", "meridian.test", "Haulage"), ("Orchard Retail Co", "orchard.test", "Retail")]:
            Prospect.objects.create(user=user, icp=icp, name=name, website=f"https://{dom}", industry=ind, source="csv")
        class F:
            def __init__(s, u, t): s.url, s.text, s.status, s.content_type = u, t, 200, "text/html"
        def fake(url, respect_robots=True):
            key = url.rstrip("/")
            return F(url, pages.get(key, pages.get(key + "/", "<html><body></body></html>")))
        ids = list(Prospect.objects.filter(user=user, domain__in=list(SITES)).values_list("id", flat=True))
        job = ResearchJob.objects.create(user=user, icp=icp, kind="research", params={"prospect_ids": ids}, fingerprint="seed", title="Research: sample workspace")
        with mock.patch("intel.agents.research.safe_fetch", side_effect=fake), mock.patch("intel.orchestrator.get_search_providers", return_value=[]), \
                mock.patch("intel.orchestrator.get_llm", return_value=None):
            run_job(job.id)
        p = Prospect.objects.get(user=user, domain="northwind.test")
        with mock.patch("intel.agents.outreach_agent.get_llm", return_value=None):
            generate_draft(user, p, icp, "email", "consultative")
        tag, _ = ProspectTag.objects.get_or_create(user=user, name="sample-data")
        for pr in Prospect.objects.filter(user=user):
            pr.tags.add(tag)
        self.stdout.write(self.style.SUCCESS("Sample workspace ready. Sign in as demo@prospectiq.test / " + opts["password"]))
