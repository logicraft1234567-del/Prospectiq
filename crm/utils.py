import re
from urllib.parse import urlparse

TWO_PART_TLDS = {"co.uk", "com.au", "co.nz", "com.ng", "co.za", "com.br", "co.in", "co.jp", "com.sg", "org.uk"}


def normalize_domain(url_or_domain: str) -> str:
    """Return a bare registrable-ish domain (no scheme, www, path)."""
    s = (url_or_domain or "").strip().lower()
    if not s:
        return ""
    if "://" not in s:
        s = "http://" + s
    try:
        host = urlparse(s).hostname or ""
    except ValueError:
        return ""
    host = host.rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if "." in host else ""


def normalize_url(url: str) -> str:
    s = (url or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "https://" + s
    p = urlparse(s)
    if p.scheme not in ("http", "https") or not p.hostname:
        return ""
    return f"{p.scheme}://{p.netloc}{p.path.rstrip('/') if p.path != '/' else ''}"


def name_key(name: str) -> str:
    n = re.sub(r"\b(inc|llc|ltd|limited|corp|corporation|co|company|gmbh|plc)\b\.?", "", (name or "").lower())
    return re.sub(r"[^a-z0-9]+", "", n)


def split_terms(text: str):
    """Split a comma/newline separated field into clean lowercase terms."""
    return [t.strip() for t in re.split(r"[,\n;]+", text or "") if t.strip()]
