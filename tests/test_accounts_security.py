import socket
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from accounts.models import IntegrationConfiguration
from intel import netsafe
from intel.models import ResearchJob
from outreach.models import OutreachDraft
from .helpers import make_icp, make_prospect, make_user


class AuthTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_registration_creates_user_with_hashed_password(self):
        r = self.client.post(reverse("accounts:register"), {"first_name": "Ada", "email": "new@example.com", "company_name": "X",
                                                            "password1": "Tr0ub4dor&3-long", "password2": "Tr0ub4dor&3-long"})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(email="new@example.com")
        self.assertNotIn("Tr0ub4dor", u.password)
        self.assertTrue(u.password.startswith(("pbkdf2", "md5")))
        self.assertEqual(u.profile.company_name, "X")

    def test_registration_rejects_weak_password_and_duplicates(self):
        make_user("dup@example.com")
        r = self.client.post(reverse("accounts:register"), {"first_name": "A", "email": "dup@example.com", "password1": "short", "password2": "short"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "already exists")

    def test_login_logout_and_protected_pages(self):
        make_user()
        self.assertEqual(self.client.get(reverse("insights:overview")).status_code, 302)
        bad = self.client.post(reverse("accounts:login"), {"username": "a@example.com", "password": "nope"})
        self.assertContains(bad, "incorrect")
        ok = self.client.post(reverse("accounts:login"), {"username": "a@example.com", "password": "Str0ng-pass-123"})
        self.assertRedirects(ok, reverse("insights:overview"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("insights:overview")).status_code, 200)
        self.client.post(reverse("accounts:logout"))
        self.assertEqual(self.client.get(reverse("crm:prospects")).status_code, 302)

    def test_logout_requires_post(self):
        make_user(); self.client.login(username="a@example.com", password="Str0ng-pass-123")
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)

    def test_login_rate_limited(self):
        make_user()
        codes = [self.client.post(reverse("accounts:login"), {"username": "a@example.com", "password": "x"}).status_code for _ in range(12)]
        self.assertIn(429, codes)

    def test_password_reset_sends_email(self):
        make_user()
        self.client.post(reverse("accounts:password_reset"), {"email": "a@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/password-reset/", mail.outbox[0].body)

    def test_csrf_enforced(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True); make_user(); c.login(username="a@example.com", password="Str0ng-pass-123")
        self.assertEqual(c.post(reverse("crm:bulk"), {"action": "delete"}).status_code, 403)

    def test_account_deletion_removes_data(self):
        u = make_user(); make_prospect(u); self.client.force_login(u)
        r = self.client.post(reverse("accounts:settings"), {"action": "delete", "confirm": "DELETE", "password": "Str0ng-pass-123"})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(User.objects.filter(pk=u.pk).exists())


class OwnershipIsolationTests(TestCase):
    def setUp(self):
        self.a, self.b = make_user("a@example.com"), make_user("b@example.com")
        self.pa = make_prospect(self.a)
        self.client.force_login(self.b)

    def test_cannot_open_or_modify_other_users_prospect(self):
        self.assertEqual(self.client.get(reverse("crm:prospect_detail", args=[self.pa.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("crm:prospect_action", args=[self.pa.pk]), {"action": "delete"}).status_code, 404)
        self.assertTrue(type(self.pa).objects.filter(pk=self.pa.pk).exists())

    def test_bulk_and_kanban_ignore_foreign_ids(self):
        self.client.post(reverse("crm:bulk"), {"action": "delete", "ids": [self.pa.pk]})
        self.assertTrue(type(self.pa).objects.filter(pk=self.pa.pk).exists())
        r = self.client.post(reverse("crm:kanban_move"), data='{"id": %d, "status": "converted"}' % self.pa.pk, content_type="application/json")
        self.assertEqual(r.status_code, 404)

    def test_api_is_scoped_to_owner(self):
        self.assertEqual(self.client.get("/api/prospects/").json()["count"], 0)
        self.assertEqual(self.client.get(f"/api/prospects/{self.pa.pk}/").status_code, 404)
        self.assertEqual(self.client.patch(f"/api/prospects/{self.pa.pk}/", {"status": "converted"}, content_type="application/json").status_code, 404)

    def test_jobs_drafts_icps_scoped(self):
        icp = make_icp(self.a)
        job = ResearchJob.objects.create(user=self.a, kind="research", fingerprint="x")
        d = OutreachDraft.objects.create(user=self.a, prospect=self.pa, body="hello world body text")
        self.assertEqual(self.client.get(reverse("insights:job_detail", args=[job.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("insights:job_status", args=[job.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("outreach:draft_action", args=[d.pk]), {"action": "delete"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("crm:icp_edit", args=[icp.pk])).status_code, 404)
        self.assertEqual(self.client.get(f"/api/jobs/{job.pk}/").status_code, 404)

    def test_user_cannot_generate_for_foreign_prospect(self):
        r = self.client.post(reverse("outreach:generate"), {"prospect": self.pa.pk, "channel": "email", "tone": "direct"})
        self.assertEqual(r.status_code, 404)

    def test_integration_keys_encrypted_at_rest(self):
        cfg = IntegrationConfiguration.objects.create(user=self.b, provider="tavily")
        cfg.set_key("tvly-secret-key-1234"); cfg.save()
        self.assertNotIn("secret", cfg.api_key_encrypted)
        self.assertEqual(cfg.get_key(), "tvly-secret-key-1234")
        page = self.client.get(reverse("accounts:integrations")).content.decode()
        self.assertNotIn("tvly-secret-key-1234", page)


class SSRFTests(TestCase):
    def test_blocks_dangerous_urls(self):
        for url in ["http://localhost/", "http://127.0.0.1/", "http://169.254.169.254/latest/meta-data", "http://10.0.0.5/",
                    "http://192.168.1.1/", "http://[::1]/", "file:///etc/passwd", "ftp://example.com", "http://user:pw@example.com/",
                    "http://example.com:8080/", "http://service.internal/", "http://0.0.0.0/"]:
            with self.assertRaises(netsafe.UnsafeURL, msg=url):
                netsafe.validate_public_url(url)

    def test_blocks_hostname_resolving_to_private_ip(self):
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.1.2.3", 80))]):
            with self.assertRaises(netsafe.UnsafeURL):
                netsafe.validate_public_url("http://looks-public.example/")

    def test_allows_public_ip(self):
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]):
            self.assertTrue(netsafe.validate_public_url("https://example.com/about"))

    def test_redirect_to_internal_address_is_blocked(self):
        class R:
            is_redirect = True; status_code = 302; headers = {"Location": "http://169.254.169.254/"}
            def close(self): pass
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]), mock.patch("requests.get", return_value=R()):
            with self.assertRaises(netsafe.UnsafeURL):
                netsafe._raw_get("https://example.com/")

    def test_robots_disallow_respected(self):
        with mock.patch.object(netsafe, "_raw_get") as g:
            g.return_value = netsafe.Fetched("u", 200, "User-agent: *\nDisallow: /private", "text/plain")
            netsafe._robots_cache.clear()
            self.assertFalse(netsafe.robots_allows("https://example.org/private/x"))
            self.assertTrue(netsafe.robots_allows("https://example.org/public"))
