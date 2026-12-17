from datetime import date, timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from crm.models import Prospect
from intel.models import EvidenceSource, ResearchFinding
from outreach.models import OutreachDraft
from .helpers import FakeLLM, make_icp, make_prospect, make_user


def seed_evidence(p):
    src = EvidenceSource.objects.create(prospect=p, url="https://northwind.test/", kind="page", content="Freight management for regional carriers. Dispatch automation.")
    f = ResearchFinding.objects.create(prospect=p, source=src, statement="Sells freight management software", quote="Freight management for regional carriers",
                                       classification="verified_fact", verification="verified", confidence="medium", category="product")
    return src, f


class OutreachTests(TestCase):
    def setUp(self):
        self.u = make_user(); self.icp = make_icp(self.u); self.p = make_prospect(self.u); self.client.force_login(self.u)
        self.url = reverse("outreach:generate")

    def gen(self, **kw):
        with mock.patch("intel.agents.outreach_agent.get_llm", return_value=kw.pop("llm", None)):
            self.client.post(self.url, dict({"prospect": self.p.pk, "channel": "email", "tone": "direct"}, **kw))
        return OutreachDraft.objects.filter(user=self.u).first()

    def test_template_draft_without_ai_uses_only_verified_quote(self):
        _, f = seed_evidence(self.p)
        d = self.gen()
        self.assertEqual(d.generated_by, "template"); self.assertIn("Freight management for regional carriers", d.body)
        self.assertIn("template", d.rationale.lower()); self.assertEqual(d.references, [f.id]); self.assertEqual(d.status, "draft")

    def test_template_without_evidence_makes_no_specific_claims(self):
        d = self.gen(); self.assertIn("No verified research", d.rationale)
        self.assertNotIn("I read", d.body)

    def test_every_tone_and_channel_generates(self):
        seed_evidence(self.p)
        for ch in ("email", "linkedin", "intro", "followup"):
            for tone in ("professional", "friendly", "direct", "consultative"):
                d = self.gen(channel=ch, tone=tone); self.assertTrue(d.body.strip()); self.assertEqual((d.channel, d.tone), (ch, tone))

    def test_ai_draft_keeps_valid_references_only(self):
        _, f = seed_evidence(self.p)
        llm = FakeLLM([{"subject": "Dispatch", "body": "Hi Northwind team, I saw you build freight tools. We help with dispatch. Open to a chat?", "rationale": "Based on their product.", "references": [f.id, 9999]}])
        d = self.gen(llm=llm); self.assertEqual(d.generated_by, "ai"); self.assertEqual(d.references, [f.id])
        self.assertIn("Verified facts", llm.calls[0]); self.assertNotIn("(none)", llm.calls[0])

    def test_ai_draft_with_invented_link_or_email_falls_back_to_template(self):
        seed_evidence(self.p)
        llm = FakeLLM([{"body": "Hi, see https://spam.example and write to ceo@made-up.test for details of our offer today.", "rationale": "x", "references": []}])
        d = self.gen(llm=llm); self.assertEqual(d.generated_by, "template")

    def test_approval_workflow_and_manual_sent(self):
        d = self.gen(); url = reverse("outreach:draft_action", args=[d.pk])
        self.client.post(url, {"action": "sent"}); d.refresh_from_db(); self.assertEqual(d.status, "draft")  # cannot skip approval
        self.client.post(url, {"action": "approve"}); d.refresh_from_db(); self.assertEqual(d.status, "approved"); self.assertIsNotNone(d.approved_at)
        self.client.post(url, {"action": "save", "subject": "S", "body": "Edited body text for approval reset"}); d.refresh_from_db()
        self.assertEqual(d.status, "draft"); self.assertEqual(d.revisions.count(), 1); self.assertEqual(d.version, 2)
        self.p.refresh_from_db(); self.assertEqual(self.p.status, "new")
        self.client.post(url, {"action": "approve"}); self.client.post(url, {"action": "sent", "set_contacted": "on"})
        d.refresh_from_db(); self.p.refresh_from_db(); self.assertEqual(d.status, "sent"); self.assertEqual(self.p.status, "contacted")

    def test_regenerate_keeps_history_and_followup(self):
        d = self.gen(); url = reverse("outreach:draft_action", args=[d.pk])
        with mock.patch("intel.agents.outreach_agent.get_llm", return_value=None):
            self.client.post(url, {"action": "tone", "tone": "friendly", "channel": "linkedin"})
        d.refresh_from_db(); self.assertEqual((d.tone, d.channel), ("friendly", "linkedin")); self.assertEqual(d.revisions.count(), 1)
        self.client.post(url, {"action": "followup", "due": (date.today() + timedelta(days=3)).isoformat(), "note": "Ping"})
        self.assertEqual(self.p.followups.count(), 1)
        page = self.client.get(reverse("outreach:studio") + f"?draft={d.pk}"); self.assertContains(page, "never sends anything")

    def test_empty_body_rejected(self):
        d = self.gen(); self.client.post(reverse("outreach:draft_action", args=[d.pk]), {"action": "save", "body": "  "})
        d.refresh_from_db(); self.assertTrue(d.body.strip())


class PagesAndApiTests(TestCase):
    """Smoke-test every major route renders for a logged-in user, empty and populated."""
    def setUp(self):
        self.u = make_user(); self.client.force_login(self.u)

    def test_all_pages_render_empty(self):
        for name in ["insights:overview", "crm:discover", "crm:prospects", "crm:icp_list", "crm:icp_new", "intel:reports", "outreach:studio",
                     "insights:activity", "insights:analytics", "accounts:integrations", "accounts:settings", "landing:home"]:
            r = self.client.get(reverse(name)); self.assertEqual(r.status_code, 200, name)
        for tab in ("web", "website", "csv", "manual", "saved"):
            self.assertEqual(self.client.get(reverse("crm:discover"), {"tab": tab}).status_code, 200, tab)
        for tab in ("profile", "appearance", "security", "data", "delete"):
            self.assertEqual(self.client.get(reverse("accounts:settings"), {"tab": tab}).status_code, 200, tab)

    def test_all_pages_render_populated(self):
        icp = make_icp(self.u); p = make_prospect(self.u, score=72, score_label="Strong fit", status="qualified")
        seed_evidence(p)
        from intel.models import IntelligenceReport, OpportunitySignal, QualificationResult, ResearchJob
        IntelligenceReport.objects.create(prospect=p, summary="S", recommended_approach="A", objections=[{"objection": "o", "response": "r"}])
        QualificationResult.objects.create(prospect=p, icp=icp, total_score=72, label="Strong fit", breakdown={"industry": {"label": "Industry fit", "weight": 25, "score": 1, "points": 25, "basis": "stated", "reason": "ok"}}, explanation="e")
        OpportunitySignal.objects.create(prospect=p, description="hiring", signal_type="hiring", quote="we are hiring")
        job = ResearchJob.objects.create(user=self.u, icp=icp, kind="research", fingerprint="f", status="completed", progress=100)
        for tab in ("overview", "evidence", "signals", "contacts", "outreach", "notes"):
            self.assertEqual(self.client.get(reverse("crm:prospect_detail", args=[p.pk]), {"tab": tab}).status_code, 200, tab)
        for name, args in [("insights:overview", []), ("intel:reports", []), ("insights:job_detail", [job.pk]), ("insights:activity", []), ("insights:analytics", []), ("crm:prospects", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("crm:prospects"), {"view": "kanban"}).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:export_data")).json()["prospects"][0]["name"], "Northwind Logistics")

    def test_healthz(self):
        self.client.logout(); self.assertEqual(self.client.get("/healthz").json(), {"status": "ok"})

    def test_api_crud_and_validation(self):
        r = self.client.post("/api/prospects/", {"name": "Via API", "website": "https://api.test"}, content_type="application/json")
        self.assertEqual(r.status_code, 201); pid = r.json()["id"]
        self.assertEqual(Prospect.objects.get(pk=pid).user, self.u)
        self.assertEqual(self.client.patch(f"/api/prospects/{pid}/", {"status": "qualified"}, content_type="application/json").json()["status"], "qualified")
        self.assertEqual(self.client.post("/api/prospects/", {"name": "  "}, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get(f"/api/prospects/{pid}/findings/").json(), [])
        self.client.logout(); self.assertIn(self.client.get("/api/prospects/").status_code, (401, 403))

    def test_notifications_and_integration_validation_honesty(self):
        from accounts.models import IntegrationConfiguration
        r = self.client.post(reverse("accounts:integration_save", args=["tavily"]), {"api_key": "bad", "action": "save"}, follow=True)
        cfg = IntegrationConfiguration.objects.get(user=self.u, provider="tavily")
        with mock.patch("requests.post") as post:
            post.return_value.status_code = 401
            self.client.post(reverse("accounts:integration_save", args=["tavily"]), {"api_key": "bad", "action": "save"})
        cfg.refresh_from_db(); self.assertEqual(cfg.status, "failed")
        with mock.patch("requests.post") as post:
            post.return_value.status_code = 200; post.return_value.json.return_value = {"results": []}
            self.client.post(reverse("accounts:integration_save", args=["tavily"]), {"api_key": "good-key-1234", "action": "save"})
        cfg.refresh_from_db(); self.assertEqual(cfg.status, "connected")
        self.assertContains(self.client.get(reverse("accounts:integrations")), "Connected")

    def test_analytics_reflect_real_records_only(self):
        d = self.client.get(reverse("insights:analytics_json")).json(); self.assertEqual(d["total"], 0); self.assertIsNone(d["conversion"]["response_rate"])
        for i, st in enumerate(["new", "contacted", "responded", "converted"]):
            make_prospect(self.u, name=f"P{i}", website=f"https://p{i}.test", status=st, score=80 if i == 0 else None)
        d = self.client.get(reverse("insights:analytics_json")).json()
        self.assertEqual(d["total"], 4); self.assertEqual(sum(d["discovery"]["values"]), 4)
        self.assertEqual(d["conversion"]["contacted"], 3); self.assertEqual(d["conversion"]["response_rate"], 66.7)
        self.assertEqual(dict(zip(d["pipeline"]["labels"], d["pipeline"]["values"]))["Won"], 1)
        csv = self.client.get(reverse("insights:analytics_export")).content.decode(); self.assertIn("Pipeline stage", csv)

    def test_overview_shows_real_counts_and_empty_state(self):
        self.assertContains(self.client.get(reverse("insights:overview")), "empty on purpose")
        make_prospect(self.u, score=75, status="qualified"); make_prospect(self.u, name="B", website="https://b.test", status="review")
        r = self.client.get(reverse("insights:overview")); self.assertEqual((r.context["total"], r.context["qualified"], r.context["awaiting"], r.context["high_priority"]), (2, 1, 1, 1))

    def test_job_lifecycle_endpoints(self):
        icp = make_icp(self.u)
        r = self.client.post(reverse("crm:discover"), {"action": "web", "icp": icp.pk, "industry": "freight", "max_prospects": 5}, follow=True)
        from intel.models import ResearchJob
        job = ResearchJob.objects.get(user=self.u)  # TASK_MODE=sync ran it: no provider configured → honest failure
        self.assertEqual(job.status, "failed"); self.assertIn("search provider", job.error)
        s = self.client.get(reverse("insights:job_status", args=[job.pk])).json(); self.assertEqual(s["status"], "failed"); self.assertFalse(s["active"])
        self.assertEqual(self.client.post(f"/api/jobs/{job.pk}/retry/").status_code, 200)
