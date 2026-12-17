"""SSRF-safe, robots-aware fetching of public web pages.

Blocks non-http(s) schemes, credentials in URLs, non-standard ports, and any host that resolves to a
loopback, private, link-local (incl. cloud metadata 169.254.169.254), multicast or reserved address.
Redirects are followed manually and every hop is re-validated.
Known limitation: DNS is resolved once for validation and again by the HTTP client, so a hostile DNS
server could in theory rebind between the two. Run the worker on a network without internal services.
"""
import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import requests
from django.conf import settings

MAX_BYTES = 1_500_000
TIMEOUT = 10
MAX_REDIRECTS = 4
ALLOWED_PORTS = {None, 80, 443}


class UnsafeURL(Exception):
    pass


class FetchError(Exception):
    pass


@dataclass
class Fetched:
    url: str
    status: int
    text: str
    content_type: str


def _ip_blocked(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved
            or a.is_unspecified or str(a) == "169.254.169.254")


def validate_public_url(url: str) -> str:
    p = urlparse((url or "").strip())
    if p.scheme not in ("http", "https"):
        raise UnsafeURL("Only http and https URLs can be researched.")
    if not p.hostname:
        raise UnsafeURL("The URL has no host name.")
    if p.username or p.password:
        raise UnsafeURL("URLs containing credentials are not allowed.")
    try:
        port = p.port
    except ValueError:
        raise UnsafeURL("The URL has an invalid port.")
    if port not in ALLOWED_PORTS:
        raise UnsafeURL("Only the standard web ports (80 and 443) are allowed.")
    host = p.hostname.lower()
    if host in ("localhost",) or host.endswith((".local", ".internal", ".localhost")):
        raise UnsafeURL("Internal host names cannot be researched.")
    try:
        ipaddress.ip_address(host)
        addrs = [host]
    except ValueError:
        try:
            addrs = list({ai[4][0] for ai in socket.getaddrinfo(host, port or (443 if p.scheme == "https" else 80),
                                                                 proto=socket.IPPROTO_TCP)})
        except socket.gaierror:
            raise UnsafeURL("That host name could not be resolved.")
    if not addrs or any(_ip_blocked(a) for a in addrs):
        raise UnsafeURL("That address points to a private or internal network and was blocked.")
    return url.strip()


_robots_cache = {}


def robots_allows(url: str) -> bool:
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    entry = _robots_cache.get(base)
    if entry and time.time() - entry[0] < 3600:
        rp = entry[1]
    else:
        rp = robotparser.RobotFileParser()
        try:
            r = _raw_get(base + "/robots.txt")
            if r.status in (401, 403):
                rp.disallow_all = True
            elif r.status >= 400:
                rp.allow_all = True
            else:
                rp.parse(r.text.splitlines())
        except (FetchError, UnsafeURL):
            rp.allow_all = True
        _robots_cache[base] = (time.time(), rp)
    return rp.can_fetch(settings.RESEARCH_USER_AGENT, url) and rp.can_fetch("*", url)


def _raw_get(url: str) -> Fetched:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        validate_public_url(current)
        try:
            resp = requests.get(current, headers={"User-Agent": settings.RESEARCH_USER_AGENT,
                                                  "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1"},
                                timeout=TIMEOUT, allow_redirects=False, stream=True)
        except requests.RequestException as exc:
            raise FetchError(f"Could not reach {urlparse(current).hostname}: {exc.__class__.__name__}")
        if resp.is_redirect or resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location")
            resp.close()
            if not loc:
                raise FetchError("Redirect without a location.")
            current = urljoin(current, loc)
            continue
        ctype = resp.headers.get("Content-Type", "").lower()
        chunks, size = [], 0
        for chunk in resp.iter_content(16384):
            size += len(chunk)
            chunks.append(chunk)
            if size > MAX_BYTES:
                break
        resp.close()
        body = b"".join(chunks)[:MAX_BYTES]
        enc = resp.encoding or "utf-8"
        return Fetched(current, resp.status_code, body.decode(enc, errors="replace"), ctype)
    raise FetchError("Too many redirects.")


def safe_fetch(url: str, respect_robots: bool = True) -> Fetched:
    """Fetch a public HTML page. Raises UnsafeURL / FetchError with user-readable messages."""
    validate_public_url(url)
    if respect_robots and not robots_allows(url):
        raise FetchError("robots.txt disallows automated access to this page, so it was not fetched.")
    result = _raw_get(url)
    if result.status in (401, 402, 403):
        raise FetchError(f"The page requires access permission (HTTP {result.status}) and was skipped.")
    if result.status >= 400:
        raise FetchError(f"The page returned HTTP {result.status}.")
    if "html" not in result.content_type and "text" not in result.content_type and result.content_type:
        raise FetchError("The URL is not an HTML or text page.")
    return result
