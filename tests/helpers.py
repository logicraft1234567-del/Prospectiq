from unittest import mock

from django.contrib.auth.models import User

from crm.models import ICPProfile, Prospect

HOME = """<html><head><title>Northwind Logistics | Freight software</title>
<meta name="description" content="Northwind Logistics builds freight management software for regional carriers."></head>
<body><h1>Freight management for regional carriers</h1><h2>Dispatch automation that saves hours</h2>
<p>We are hiring dispatchers and two engineers. Founded in 2012 in Leeds, United Kingdom. Manual invoicing slows down carriers.</p>
<a href="/about">About us</a><a href="/contact">Contact</a><a href="mailto:hello@northwind.test">Email</a>
<a href="https://www.linkedin.com/company/northwind-test">LinkedIn</a></body></html>"""
ABOUT = "<html><head><title>About</title></head><body><p>Northwind Logistics was established in 2012. We serve carriers across the UK.</p></body></html>"
CONTACT = "<html><body><p>Reach sales at sales@northwind.test or call us.</p><a href='tel:+441130000000'>Call</a></body></html>"


class FakeFetched:
    def __init__(self, url, text):
        self.url, self.text, self.status, self.content_type = url, text, 200, "text/html"


def fake_safe_fetch(url, respect_robots=True):
    if url.rstrip("/").endswith("/about"):
        return FakeFetched(url, ABOUT)
    if url.rstrip("/").endswith("/contact"):
        return FakeFetched(url, CONTACT)
    return FakeFetched(url, HOME)


def make_user(email="a@example.com", pw="Str0ng-pass-123"):
    return User.objects.create_user(username=email, email=email, password=pw, first_name="Ada")


def make_icp(user, **kw):
    d = dict(user=user, name="UK carriers", business_name="RouteAI", offering="Dispatch automation software",
             target_industries="freight, logistics", geographic_market="United Kingdom", customer_type="carriers",
             pain_points="manual invoicing, slow dispatch", problems_solved="Reduces manual invoicing time", is_default=True)
    d.update(kw)
    return ICPProfile.objects.create(**d)


def make_prospect(user, **kw):
    d = dict(user=user, name="Northwind Logistics", website="https://northwind.test", industry="Freight", location="Leeds, United Kingdom")
    d.update(kw)
    return Prospect.objects.create(**d)


class FakeLLM:
    """Scripted LLM: responses is a list of dicts or callables returning dicts."""
    model = "fake"

    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
        self.tokens_in = self.tokens_out = 0

    def chat_json(self, system, user, schema, **kw):
        from intel.schema import validate
        self.calls.append(user)
        r = self.responses.pop(0) if self.responses else {}
        r = r(user) if callable(r) else r
        self.tokens_in += 10
        self.tokens_out += 5
        return validate(r, schema)
