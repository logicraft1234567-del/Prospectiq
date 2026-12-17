"""Turn fetched HTML into plain text plus publicly listed contact details."""
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\s().-]{7,17}\d)(?!\d)")
PLACEHOLDER_EMAIL = ("example.com", "sentry.io", "wixpress.com", "yourdomain", "domain.com", "email.com")
LINK_HINTS = {"about": ("about", "company", "who-we-are", "our-story"),
              "products": ("product", "service", "solution", "platform", "what-we-do", "offering"),
              "careers": ("career", "jobs", "hiring", "join-us"),
              "news": ("news", "press", "blog", "updates", "insights", "media"),
              "contact": ("contact", "get-in-touch", "reach-us"),
              "team": ("team", "leadership", "people", "management")}
MAX_TEXT = 20000


@dataclass
class PageData:
    url: str
    title: str = ""
    description: str = ""
    headings: list = field(default_factory=list)
    text: str = ""
    emails: list = field(default_factory=list)
    phones: list = field(default_factory=list)
    linkedin: list = field(default_factory=list)
    links: dict = field(default_factory=dict)  # kind -> url
    org: dict = field(default_factory=dict)
    published: date | None = None

    @property
    def content_hash(self):
        return hashlib.sha256(self.text.encode()).hexdigest()


def _parse_date(s):
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    return None


def parse_page(html: str, url: str) -> PageData:
    soup = BeautifulSoup(html, "html.parser")
    pd = PageData(url=url)
    pd.title = (soup.title.string or "").strip()[:300] if soup.title and soup.title.string else ""
    md = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    pd.description = (md.get("content") or "").strip()[:600] if md else ""
    if not pd.title:
        og = soup.find("meta", attrs={"property": "og:site_name"}) or soup.find("meta", attrs={"property": "og:title"})
        pd.title = (og.get("content") or "").strip()[:300] if og else ""
    # publication date metadata (only when the page declares it)
    for sel in ({"property": "article:published_time"}, {"name": "date"}, {"itemprop": "datePublished"}):
        tag = soup.find("meta", attrs=sel)
        if tag and _parse_date(tag.get("content")):
            pd.published = _parse_date(tag.get("content"))
            break
    if not pd.published:
        t = soup.find("time", attrs={"datetime": True})
        if t:
            pd.published = _parse_date(t["datetime"])
    # JSON-LD organization data
    for s in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(s.string or "")
        except (ValueError, TypeError):
            continue
        for node in (data if isinstance(data, list) else [data]):
            if isinstance(node, dict) and str(node.get("@type", "")).lower() in ("organization", "localbusiness", "corporation"):
                pd.org = {k: node.get(k) for k in ("name", "telephone", "email", "description", "foundingDate") if node.get(k)}
                addr = node.get("address")
                if isinstance(addr, dict):
                    pd.org["address"] = ", ".join(str(addr.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry") if addr.get(k))
    # links
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        low = href.lower()
        if low.startswith("mailto:"):
            for e in EMAIL_RE.findall(href):
                pd.emails.append(e.lower())
            continue
        if low.startswith("tel:"):
            pd.phones.append(re.sub(r"[^\d+]", "", href[4:]))
            continue
        full = urljoin(url, href)
        if "linkedin.com/" in full and ("/company/" in full or "/in/" in full):
            pd.linkedin.append(full.split("?")[0])
            continue
        if urlparse(full).netloc.replace("www.", "") != urlparse(url).netloc.replace("www.", ""):
            continue
        path = urlparse(full).path.lower()
        for kind, hints in LINK_HINTS.items():
            if kind not in pd.links and any(h in path for h in hints) and path.count("/") <= 3:
                pd.links[kind] = full.split("#")[0]
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "form"]):
        tag.decompose()
    pd.headings = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])][:25]
    pd.headings = [h for h in pd.headings if 3 < len(h) < 160]
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    pd.text = text[:MAX_TEXT]
    for e in EMAIL_RE.findall(text):
        pd.emails.append(e.lower())
    pd.emails = [e for e in dict.fromkeys(pd.emails) if not any(b in e for b in PLACEHOLDER_EMAIL)
                 and not e.endswith((".png", ".jpg", ".svg", ".webp"))][:6]
    pd.phones = list(dict.fromkeys(pd.phones))[:3]
    pd.linkedin = list(dict.fromkeys(pd.linkedin))[:3]
    return pd
