from datetime import date, timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from crm.models import DEFAULT_WEIGHTS, Prospect, ProspectContact
from intel.agents.qualification import compose, score_dimensions
from intel.agents.verification import check_item, quote_match
from intel.llm import LLMClient, LLMError
from intel.models import (AgentExecution, EvidenceSource, IntelligenceReport, OpportunitySignal, QualificationResult,
                          ResearchFinding, ResearchJob)
from intel.providers import SearchResult
from intel.schema import SchemaError, validate
from intel.tasks import create_job, enqueue, recover_stale, retry
from .helpers import FakeLLM, fake_safe_fetch, make_icp, make_prospect, make_user


class SchemaTests(TestCase):
    def test_validator(self):
        s = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string", "maxLength": 3}, "b": {"type": "string", "enum": ["x"]}}}
        validate({"a": "ok"}, s)
        for bad in ({}, {"a": 5}, {"a": "toolong"}, {"a": "ok", "b": "y"}):
            with self.assertRaises(SchemaError):
                validate(bad, s)

    def test_llm_client_retries_then_rejects_invalid_output(self):
        c = LLMClient("k", "m")
        with mock.patch.object(c, "_post", side_effect=["not json", "{\"wrong\": 1}"]):
            with self.assertRaises(LLMError):
                c.chat_json("s", "u", {"type": "object", "required": ["ok"]})
        with mock.patch.object(c, "_post", side_effect=["```json\n{\"ok\": true}\n```"]):
            self.assertEqual(c.chat_json("s", "u", {"type": "object", "required": ["ok"]}), {"ok": True})


class QualificationScoringTests(TestCase):
    def setUp(self):
        self.u = make_user(); self.icp = make_icp(self.u)

    def test_good_match_scores_high_with_reasons(self):
        p = make_prospect(self.u)
        text = "Freight software for carriers in the United Kingdom. Manual invoicing and slow dispatch are costly. hiring"
        d = score_dimensions(self.icp, p, text, n_pages=3, n_verified=4, n_signals=1)
        score, label, bd, excluded = compose(self.icp, d)
        self.assertGreaterEqual(score, 70); self.assertEqual(label, "Strong fit"); self.assertFalse(excluded)
        self.assertEqual(set(bd), set(DEFAULT_WEIGHTS))
        self.assertAlmostEqual(sum(v["points"] for v in bd.values()), score, delta=1)

    def test_missing_information_scores_zero_not_positive(self):
        p = make_prospect(self.u, industry="", location="", website="", description="")
        d = score_dimensions(self.icp, p, "", n_pages=0, n_verified=0, n_signals=0)
        score, label, bd, _ = compose(self.icp, d)
        self.assertEqual(score, 0); self.assertEqual(label, "Insufficient evidence")
        self.assertTrue(all(v["basis"] == "unknown" for v in bd.values()))

    def test_unknown_icp_fields_do_not_boost(self):
        icp = make_icp(self.u, name="blank", target_industries="", geographic_market="", customer_type="", pain_points="", problems_solved="")
        d = score_dimensions(icp, make_prospect(self.u, website="https://b.test"), "freight logistics United Kingdom", 3, 4, 0)
        self.assertEqual(d["industry"]["basis"], "unknown"); self.assertEqual(d["geography"]["score"], 0)

    def test_excluded_industry_flagged(self):
        icp = make_icp(self.u, name="ex", excluded_industries="gambling")
        p = make_prospect(self.u, website="https://c.test", description="Online gambling platform")
        score, label, bd, excluded = compose(icp, score_dimensions(icp, p, "", 1, 1, 0))
        self.assertTrue(excluded); self.assertEqual(label, "Excluded")

    def test_weights_are_configurable(self):
        p = make_prospect(self.u, website="https://d.test")
        d = score_dimensions(self.icp, p, "freight United Kingdom carriers", 3, 4, 0)
        base = compose(self.icp, d)[0]
        self.icp.weights = dict(DEFAULT_WEIGHTS, industry=100, business_model=0, characteristics=0, problem=0, evidence=0, geography=0)
        self.assertEqual(compose(self.icp, d)[0], 100)
        self.assertNotEqual(base, 100)


class VerificationTests(TestCase):
    def setUp(self):
        self.u = make_user(); self.p = make_prospect(self.u)
        self.src = EvidenceSource.objects.create(prospect=self.p, url="https://northwind.test/", kind="page", content="We were founded in 2012 and serve carriers across the UK.")

    def finding(self, **kw):
        d = dict(prospect=self.p, statement="s", classification="verified_fact", source=self.src, quote="founded in 2012 and serve carriers")
        d.update(kw); return ResearchFinding(**d)

    def test_quote_match_levels(self):
        self.assertEqual(quote_match("Founded in 2012", self.src.content)[0], "exact")
        self.assertEqual(quote_match("we were founded in 2015 and serve carriers across", self.src.content)[0], "partial")
        self.assertEqual(quote_match("an entirely different claim about robots", self.src.content)[0], "none")

    def test_supported_fact_verified(self):
        f = self.finding(); check_item(f)
        self.assertEqual((f.verification, f.classification), ("verified", "verified_fact")); self.assertEqual(f.confidence, "medium")
        self.assertIn("Publication date unavailable", f.verification_note)

    def test_unsupported_fact_downgraded_to_hypothesis(self):
        f = self.finding(quote="The company just raised fifty million dollars"); check_item(f)
        self.assertEqual((f.verification, f.classification, f.confidence), ("unsupported", "hypothesis", "low"))

    def test_missing_source_url_cannot_be_fact(self):
        f = self.finding(source=None); check_item(f)
        self.assertEqual((f.classification, f.verification), ("hypothesis", "unsupported"))

    def test_stale_evidence_flagged(self):
        f = self.finding(event_date=date.today() - timedelta(days=900)); check_item(f)
        self.assertIn("stale", f.verification_note.lower()); self.assertEqual(f.confidence, "medium")

    def test_dated_fact_gets_high_confidence(self):
        f = self.finding(event_date=date.today() - timedelta(days=10)); check_item(f)
        self.assertEqual(f.confidence, "high")


def pipeline_job(user, icp, prospects):
    job = ResearchJob.objects.create(user=user, icp=icp, kind="research", params={"prospect_ids": [p.id for p in prospects]}, fingerprint="t")
    return job


@mock.patch("intel.agents.research.safe_fetch", side_effect=fake_safe_fetch)
@mock.patch("intel.orchestrator.get_search_providers", return_value=[])
class OrchestratorTests(TestCase):
    def setUp(self):
        self.u = make_user(); self.icp = make_icp(self.u); self.p = make_prospect(self.u)

    def run_job(self, job):
        from intel.orchestrator import run_job
        run_job(job.id); job.refresh_from_db(); return job

    def test_full_pipeline_without_ai_is_honest(self, _prov, _fetch):
        with mock.patch("intel.orchestrator.get_llm", return_value=None):
            job = self.run_job(pipeline_job(self.u, self.icp, [self.p]))
        self.assertIn(job.status, ("completed", "review"))
        self.assertEqual(job.progress, 100)
        agents = list(job.executions.values_list("agent", flat=True))
        self.assertEqual(agents, ["research", "opportunity", "contact", "verification", "qualification"])
        self.assertTrue(all(not e.used_ai for e in job.executions.all()))
        self.p.refresh_from_db()
        self.assertEqual(self.p.research_state, "done"); self.assertIsNotNone(self.p.score)
        self.assertGreaterEqual(self.p.sources.filter(kind="page").count(), 2)
        for f in ResearchFinding.objects.filter(prospect=self.p):
            self.assertTrue(f.source and f.source.url); self.assertNotEqual(f.verification, "unchecked")
        self.assertTrue(OpportunitySignal.objects.filter(prospect=self.p, signal_type="hiring", classification="verified_fact").exists())
        emails = set(ProspectContact.objects.filter(prospect=self.p).values_list("email", flat=True))
        self.assertIn("hello@northwind.test", emails); self.assertIn("sales@northwind.test", emails)
        self.assertTrue(all(c.verification == "listed" for c in ProspectContact.objects.filter(prospect=self.p).exclude(email="")))
        self.assertFalse(ProspectContact.objects.filter(prospect=self.p).exclude(name="").exists())  # no invented people
        self.assertTrue(QualificationResult.objects.filter(prospect=self.p).exists())
        rep = IntelligenceReport.objects.get(prospect=self.p); self.assertFalse(rep.used_ai)
        self.assertEqual(self.p.status, "qualified" if self.p.score >= 60 else "review")

    def test_rerun_does_not_duplicate_findings_or_contacts(self, _prov, _fetch):
        with mock.patch("intel.orchestrator.get_llm", return_value=None):
            self.run_job(pipeline_job(self.u, self.icp, [self.p]))
            n1 = (ResearchFinding.objects.filter(prospect=self.p).count(), ProspectContact.objects.filter(prospect=self.p).count(), self.p.sources.count())
            self.run_job(pipeline_job(self.u, self.icp, [self.p]))
        n2 = (ResearchFinding.objects.filter(prospect=self.p).count(), ProspectContact.objects.filter(prospect=self.p).count(), self.p.sources.count())
        self.assertEqual(n1, n2)

    def test_ai_findings_with_fabricated_quote_are_downgraded(self, _prov, _fetch):
        llm = FakeLLM([
            {"findings": [{"category": "product", "statement": "Builds freight software", "classification": "verified_fact", "confidence": "high", "source_index": 0, "quote": "Freight management for regional carriers"},
                          {"category": "development", "statement": "Raised a Series B", "classification": "verified_fact", "confidence": "high", "source_index": 0, "quote": "We closed a 40 million Series B led by famous investors"}]},
            {"signals": []}, {"people": []},
            {"judgements": [], "explanation": "Fits."},
            {"summary": "Northwind builds freight software.", "recommended_approach": "Lead with dispatch.", "objections": []}])
        with mock.patch("intel.orchestrator.get_llm", return_value=llm):
            job = self.run_job(pipeline_job(self.u, self.icp, [self.p]))
        good = ResearchFinding.objects.get(prospect=self.p, statement="Builds freight software")
        bad = ResearchFinding.objects.get(prospect=self.p, statement="Raised a Series B")
        self.assertEqual((good.verification, good.classification), ("verified", "verified_fact"))
        self.assertEqual((bad.verification, bad.classification, bad.confidence), ("unsupported", "hypothesis", "low"))
        self.assertTrue(IntelligenceReport.objects.get(prospect=self.p).used_ai)
        self.assertGreater(job.tokens_in, 0)

    def test_ai_people_not_on_page_are_rejected(self, _prov, _fetch):
        llm = FakeLLM([{"findings": []}, {"signals": []},
                       {"people": [{"name": "Jane Roe", "role": "CEO", "quote": "Jane Roe, CEO of Northwind", "source_index": 0}]},
                       {"judgements": [], "explanation": "x"}, {"summary": "s", "recommended_approach": "a", "objections": []}])
        with mock.patch("intel.orchestrator.get_llm", return_value=llm):
            self.run_job(pipeline_job(self.u, self.icp, [self.p]))
        self.assertFalse(ProspectContact.objects.filter(prospect=self.p, name="Jane Roe").exists())

    def test_ai_failure_falls_back_and_job_needs_review(self, _prov, _fetch):
        class Broken(FakeLLM):
            def chat_json(self, *a, **k):
                raise LLMError("Groq rate limit reached (429). Retry shortly.")
        with mock.patch("intel.orchestrator.get_llm", return_value=Broken([])):
            job = self.run_job(pipeline_job(self.u, self.icp, [self.p]))
        self.assertEqual(job.status, "review"); self.assertIn("rule-based", job.error.lower())
        self.assertTrue(ResearchFinding.objects.filter(prospect=self.p).exists())

    def test_unreachable_site_fails_cleanly_and_retry_works(self, _prov, fetch):
        from intel.netsafe import FetchError
        fetch.side_effect = FetchError("Could not reach northwind.test: ConnectionError")
        with mock.patch("intel.orchestrator.get_llm", return_value=None):
            job = self.run_job(pipeline_job(self.u, self.icp, [self.p]))
        self.assertEqual(job.status, "review"); self.assertIn("Could not reach", job.executions.first().error)
        self.p.refresh_from_db(); self.assertEqual(self.p.research_state, "failed")
        fetch.side_effect = fake_safe_fetch
        with mock.patch("intel.orchestrator.get_llm", return_value=None):
            self.assertTrue(retry(job))
        job.refresh_from_db(); self.assertIn(job.status, ("completed", "review")); self.assertEqual(job.attempts, 2)
        self.p.refresh_from_db(); self.assertEqual(self.p.research_state, "done")

    def test_job_cannot_run_twice(self, _prov, _fetch):
        job = pipeline_job(self.u, self.icp, [self.p])
        with mock.patch("intel.orchestrator.get_llm", return_value=None):
            self.run_job(job)
            n = job.executions.count()
            from intel.orchestrator import run_job
            run_job(job.id)  # status no longer queued → ignored
        self.assertEqual(job.executions.count(), n)


class DiscoveryTests(TestCase):
    RESULTS = [SearchResult("Northwind Logistics | Freight", "https://www.northwind.test/home", "Freight software.", "tavily"),
               SearchResult("Top 10 freight companies", "https://www.linkedin.com/company/x", "list", "tavily"),
               SearchResult("Southwind Haulage - Home", "https://southwind.test/", "Haulage firm in Leeds.", "tavily"),
               SearchResult("Northwind again", "https://northwind.test/blog", "dup domain", "tavily")]

    def setUp(self):
        self.u = make_user(); self.icp = make_icp(self.u)

    class Prov:
        name = "tavily"
        def __init__(self, results): self.results = results
        def search(self, q, n=10): return self.results

    def run_discovery(self, providers):
        job, _ = create_job(self.u, "discovery", {"industry": "freight", "max_prospects": 8}, self.icp, "d")
        from intel.orchestrator import run_job
        with mock.patch("intel.orchestrator.get_search_providers", return_value=providers), mock.patch("intel.orchestrator.get_llm", return_value=None), \
                mock.patch("intel.agents.research.safe_fetch", side_effect=fake_safe_fetch), mock.patch("intel.agents.discovery.DiscoveryAgent.build_queries", return_value=["q1"]):
            run_job(job.id)
        job.refresh_from_db(); return job

    def test_discovery_creates_real_deduped_prospects_with_evidence(self):
        job = self.run_discovery([self.Prov(self.RESULTS)])
        names = set(Prospect.objects.filter(user=self.u).values_list("domain", flat=True))
        self.assertEqual(names, {"northwind.test", "southwind.test"})  # linkedin blocked, duplicate domain merged
        p = Prospect.objects.get(domain="southwind.test"); self.assertEqual(p.name, "Southwind Haulage"); self.assertEqual(p.source, "web")
        self.assertTrue(p.sources.filter(kind="search_result", provider="tavily").exists())
        self.assertEqual(job.executions.filter(agent="discovery").count(), 1)

    def test_rerunning_same_search_creates_no_duplicates(self):
        self.run_discovery([self.Prov(self.RESULTS)])
        n = Prospect.objects.filter(user=self.u).count()
        self.run_discovery([self.Prov(self.RESULTS)])
        self.assertEqual(Prospect.objects.filter(user=self.u).count(), n)

    def test_no_provider_fails_with_actionable_message_and_fabricates_nothing(self):
        job = self.run_discovery([])
        self.assertEqual(job.status, "failed"); self.assertIn("No search provider is configured", job.error)
        self.assertEqual(Prospect.objects.filter(user=self.u).count(), 0)

    def test_identical_active_job_not_duplicated(self):
        a, c1 = create_job(self.u, "discovery", {"industry": "x"}, self.icp); b, c2 = create_job(self.u, "discovery", {"industry": "x"}, self.icp)
        self.assertEqual(a.pk, b.pk); self.assertTrue(c1); self.assertFalse(c2)

    def test_stale_running_job_recovered(self):
        j = ResearchJob.objects.create(user=self.u, kind="research", fingerprint="z", status="running", heartbeat_at=timezone.now() - timedelta(minutes=30))
        self.assertEqual(recover_stale(), 1); j.refresh_from_db(); self.assertEqual(j.status, "failed")
