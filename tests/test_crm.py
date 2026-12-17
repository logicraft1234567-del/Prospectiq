import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from crm.models import ICPProfile, Prospect, ProspectContact, ProspectTag
from crm.csvio import csv_response
from .helpers import make_icp, make_prospect, make_user

ICP_POST = {"name": "Test ICP", "business_name": "Acme", "offering": "Widgets", "target_industries": "freight", "w_industry": 25, "w_business_model": 20,
            "w_characteristics": 15, "w_problem": 20, "w_evidence": 10, "w_geography": 10}


class ICPTests(TestCase):
    def setUp(self):
        self.u = make_user(); self.client.force_login(self.u)

    def test_create_icp_stores_weights_and_first_is_default(self):
        data = dict(ICP_POST, w_industry=50, w_geography=0)
        r = self.client.post(reverse("crm:icp_new"), data)
        self.assertEqual(r.status_code, 302)
        icp = ICPProfile.objects.get(user=self.u)
        self.assertTrue(icp.is_default)
        self.assertEqual(icp.weights["industry"], 50)
        self.assertAlmostEqual(sum(icp.normalized_weights().values()), 1.0)

    def test_requires_fields_and_nonzero_weights(self):
        r = self.client.post(reverse("crm:icp_new"), {"name": "x"})
        self.assertEqual(r.status_code, 200)
        zero = {k: 0 for k in ICP_POST if k.startswith("w_")}
        r = self.client.post(reverse("crm:icp_new"), dict(ICP_POST, **zero))
        self.assertContains(r, "weight must be above zero")


class ProspectTests(TestCase):
    def setUp(self):
        self.u = make_user(); self.client.force_login(self.u); make_icp(self.u)

    def test_manual_create_and_duplicate_detection(self):
        data = {"action": "manual", "name": "Acme Ltd", "website": "https://www.acme.test/about", "priority": "medium"}
        self.assertEqual(self.client.post(reverse("crm:discover"), data).status_code, 302)
        p = Prospect.objects.get(user=self.u)
        self.assertEqual(p.domain, "acme.test")
        r = self.client.post(reverse("crm:discover"), dict(data, name="Acme Again", website="http://acme.test"))
        self.assertContains(r, "Already in your list")
        self.assertEqual(Prospect.objects.filter(user=self.u).count(), 1)

    def test_same_domain_allowed_for_different_users(self):
        other = make_user("o@example.com")
        make_prospect(self.u, website="https://same.test", name="S"); make_prospect(other, website="https://same.test", name="S")
        self.assertEqual(Prospect.objects.filter(domain="same.test").count(), 2)

    def test_status_not_changed_by_drafting_and_tags_notes_contacts(self):
        p = make_prospect(self.u)
        self.client.post(reverse("outreach:generate"), {"prospect": p.pk, "channel": "email", "tone": "friendly"})
        p.refresh_from_db(); self.assertEqual(p.status, "new")
        url = reverse("crm:prospect_action", args=[p.pk])
        self.client.post(url, {"action": "tag", "tags": "hot, uk"}); self.assertEqual(p.tags.count(), 2)
        self.client.post(url, {"action": "note", "body": "Call after Q3"}); self.assertEqual(p.notes.count(), 1)
        self.client.post(url, {"action": "contact", "name": "Jo", "email": "jo@x.test"})
        c = ProspectContact.objects.get(prospect=p); self.assertEqual(c.verification, "unverified")
        self.client.post(url, {"action": "status", "status": "contacted"}); p.refresh_from_db(); self.assertEqual(p.status, "contacted")

    def test_filters_sort_pagination_and_kanban(self):
        for i in range(25):
            make_prospect(self.u, name=f"Co{i:02d}", website=f"https://co{i}.test", score=i)
        r = self.client.get(reverse("crm:prospects"), {"sort": "score"}); self.assertEqual(len(r.context["page"]), 20)
        self.assertEqual(r.context["page"][0].score, 24)
        self.assertEqual(self.client.get(reverse("crm:prospects"), {"q": "Co07"}).context["total"], 1)
        k = self.client.get(reverse("crm:prospects"), {"view": "kanban"}); self.assertEqual(len(k.context["columns"]), 8)
        p = Prospect.objects.filter(user=self.u).first()
        r = self.client.post(reverse("crm:kanban_move"), data='{"id": %d, "status": "qualified"}' % p.pk, content_type="application/json")
        self.assertEqual(r.json()["status"], "qualified")

    def test_bulk_tag_and_export_neutralises_formulas(self):
        a = make_prospect(self.u, name="=SUM(1+1)", website="https://a.test"); b = make_prospect(self.u, name="B", website="https://b.test")
        self.client.post(reverse("crm:bulk"), {"action": "tag", "ids": [a.pk, b.pk], "tags": "batch"})
        self.assertEqual(ProspectTag.objects.get(name="batch").prospects.count(), 2)
        r = self.client.get(reverse("crm:prospect_export"))
        text = r.content.decode()
        self.assertIn("'=SUM(1+1)", text); self.assertIn("Not found", text)


class CSVImportTests(TestCase):
    CSV = "Company,Website,Industry,Email\nAlpha,alpha.test,Freight,a@alpha.test\nBeta,,Retail,\n,gamma.test,,\nAlpha Dup,https://alpha.test,,\nBadSite,not a url,,bad-email\n"

    def setUp(self):
        self.u = make_user(); self.client.force_login(self.u)
        make_prospect(self.u, name="Existing", website="https://beta2.test")

    def upload(self, text=None):
        f = SimpleUploadedFile("p.csv", (text or self.CSV).encode(), content_type="text/csv")
        return self.client.post(reverse("crm:csv_upload"), {"file": f})

    def test_full_flow_validates_detects_duplicates_and_imports_valid_only(self):
        self.assertRedirects(self.upload(), reverse("crm:csv_map"), fetch_redirect_response=False)
        page = self.client.get(reverse("crm:csv_map")); self.assertContains(page, "Map your columns")
        mapping = {"map_name": 0, "map_website": 1, "map_industry": 2, "map_contact_email": 3}
        r = self.client.post(reverse("crm:csv_map"), dict(mapping, action="validate"))
        rep = {x["line"]: x for x in r.context["report"]}
        self.assertEqual(rep[2]["status"], "valid"); self.assertEqual(rep[3]["status"], "valid")
        self.assertEqual(rep[4]["status"], "invalid"); self.assertIn("Company name is required.", rep[4]["errors"])
        self.assertEqual(rep[5]["status"], "duplicate")
        self.assertEqual(rep[6]["status"], "invalid")
        self.assertEqual(Prospect.objects.filter(user=self.u).count(), 1)  # nothing imported at validate
        r = self.client.post(reverse("crm:csv_map"), dict(mapping, action="import"))
        self.assertEqual(r.context["created"], 2); self.assertEqual(r.context["n_skipped"], 3)
        self.assertEqual(Prospect.objects.filter(user=self.u, source="csv").count(), 2)
        self.assertTrue(ProspectContact.objects.filter(email="a@alpha.test", verification="unverified").exists())

    def test_reimport_is_all_duplicates(self):
        self.upload(); m = {"map_name": 0, "map_website": 1}
        self.client.post(reverse("crm:csv_map"), dict(m, action="import"))
        self.upload(); r = self.client.post(reverse("crm:csv_map"), dict(m, action="validate"))
        self.assertEqual(r.context["summary"]["valid"], 0)

    def test_rejects_bad_files(self):
        r = self.client.post(reverse("crm:csv_upload"), {"file": SimpleUploadedFile("x.txt", b"a,b")}, follow=True)
        self.assertContains(r, "Upload a .csv file")
        r = self.upload("only,header\n"); self.assertEqual(r.status_code, 302)
        r = self.client.get(reverse("crm:csv_map"), follow=True)
        self.assertNotContains(r, "Map your columns")
