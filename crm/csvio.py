"""CSV import (preview → map → validate → import) and export helpers."""
import csv
import io

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email

from .models import Prospect
from .utils import name_key, normalize_domain, normalize_url

FIELDS = [("name", "Company name *"), ("website", "Website"), ("industry", "Industry"), ("location", "Location"),
          ("description", "Description"), ("employee_range", "Company size"), ("contact_name", "Contact name"),
          ("contact_role", "Contact role"), ("contact_email", "Contact email"), ("contact_phone", "Contact phone"),
          ("tags", "Tags (semicolon separated)")]
GUESS = {"name": ["company", "company name", "name", "business", "organization", "organisation"],
         "website": ["website", "url", "site", "domain", "web"], "industry": ["industry", "sector", "vertical"],
         "location": ["location", "city", "country", "address", "region", "hq"], "description": ["description", "about", "summary"],
         "employee_range": ["size", "employees", "headcount", "company size"], "contact_name": ["contact", "contact name", "person"],
         "contact_role": ["title", "role", "job title", "position"], "contact_email": ["email", "contact email", "e-mail"],
         "contact_phone": ["phone", "telephone", "tel", "mobile"], "tags": ["tags", "labels"]}


def read_csv(raw: bytes, max_rows: int):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in reader if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ValueError("The file needs a header row and at least one data row.")
    header, data = [h.strip() for h in rows[0]], rows[1:]
    if len(data) > max_rows:
        raise ValueError(f"The file has {len(data)} rows; the limit is {max_rows}. Split it and import in parts.")
    return header, data


def guess_mapping(header):
    low = [h.lower() for h in header]
    mapping = {}
    for key, names in GUESS.items():
        for n in names:
            if n in low:
                mapping[key] = low.index(n)
                break
    return mapping


def validate_rows(user, data, mapping):
    """Returns list of dicts {row, line, status: valid|duplicate|invalid, errors, record}."""
    out, seen_dom, seen_name = [], set(), set()
    existing_dom = set(Prospect.objects.filter(user=user).exclude(domain="").values_list("domain", flat=True))
    existing_name = set(Prospect.objects.filter(user=user).values_list("name_key", flat=True))
    url_validator = URLValidator(schemes=["http", "https"])
    for i, row in enumerate(data, start=2):
        get = lambda k: (row[mapping[k]].strip() if k in mapping and mapping[k] < len(row) else "")
        rec = {k: get(k) for k, _ in FIELDS}
        errors = []
        if not rec["name"]:
            errors.append("Company name is required.")
        if rec["website"]:
            rec["website"] = normalize_url(rec["website"])
            try:
                url_validator(rec["website"])
            except ValidationError:
                errors.append("Website is not a valid URL.")
                rec["website"] = ""
        if rec["contact_email"]:
            try:
                validate_email(rec["contact_email"])
            except ValidationError:
                errors.append("Contact email is not valid.")
        dom, nk = normalize_domain(rec["website"]), name_key(rec["name"])
        status = "invalid" if errors else "valid"
        if not errors:
            if (dom and (dom in existing_dom or dom in seen_dom)) or (not dom and nk and (nk in existing_name or nk in seen_name)):
                status, errors = "duplicate", ["Already in your prospects" if (dom in existing_dom or nk in existing_name) else "Duplicate within this file"]
            else:
                seen_dom.add(dom)
                seen_name.add(nk)
        out.append({"line": i, "status": status, "errors": errors, "record": rec})
    return out


PROSPECT_EXPORT = ["name", "website", "industry", "location", "status", "priority", "score", "score_label", "source",
                   "tags", "primary_email", "discovered_at"]


def prospect_rows(qs):
    yield PROSPECT_EXPORT
    for p in qs.prefetch_related("tags", "contacts"):
        email = next((c.email for c in p.contacts.all() if c.email), "Not found")
        yield [p.name, p.website, p.industry, p.location, p.get_status_display(), p.get_priority_display(),
               "" if p.score is None else p.score, p.score_label, p.get_source_display(),
               ";".join(t.name for t in p.tags.all()), email, p.discovered_at.date().isoformat()]


def csv_response(filename, rows):
    from django.http import HttpResponse
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    w = csv.writer(resp)
    for r in rows:
        # neutralise spreadsheet formula injection
        w.writerow([("'" + c) if isinstance(c, str) and c[:1] in "=+-@" and len(c) > 1 else c for c in r])
    return resp
