"""TÜV Rheinland Certipedia: public management-system certificate database.

Being listed here means TÜV Rheinland considers the certificate active;
certificates are removed when they expire or are withdrawn.

robots.txt: User-agent * / Allow: /  — all paths allowed.
Rate: 1 request per 3 seconds (conservative). Cached 7 days.
"""
import json
import re
import time
from datetime import datetime, timedelta
from urllib.parse import unquote_plus

import httpx

from ..db import connect

UA = "SupplierSearch/1.0 (student project; low-volume certificate checks)"
_SEARCH_URL = "https://www.certipedia.com/search/matching_system_certificates"
_GAP = 3.0
_CACHE_DAYS = 7
_DEMO_ID = re.compile(r"^0+\d{0,5}$")  # e.g. 0000000001 (placeholder entries on the site)

_last_req: float = 0.0

_STD_RE = re.compile(
    r"\b(IATF\s*16949|ISO\s*\d{4,5}(?::\d{4})?|EN\s+ISO\s+\d+[-\d]*"
    r"|AS\s*9100[A-C]?|OHSAS\s*18001|AS\s*EN\s*9100|MM\+AD2000[A-Z0-9]*)\b",
    re.I,
)
_INDIA_RE = re.compile(r"\bIndia\b", re.I)


def _throttle() -> None:
    global _last_req
    wait = _GAP - (time.monotonic() - _last_req)
    if wait > 0:
        time.sleep(wait)
    _last_req = time.monotonic()


def _get_cache(query: str) -> list[dict] | None:
    with connect() as c:
        row = c.execute(
            "SELECT results, fetched_at FROM certipedia_cache WHERE query=?", (query,)
        ).fetchone()
    if not row:
        return None
    age = datetime.utcnow() - datetime.fromisoformat(row["fetched_at"])
    if age > timedelta(days=_CACHE_DAYS):
        return None
    return json.loads(row["results"])


def _set_cache(query: str, results: list[dict]) -> None:
    with connect() as c:
        c.execute(
            "INSERT OR REPLACE INTO certipedia_cache(query, results, fetched_at) VALUES(?,?,?)",
            (query, json.dumps(results), datetime.utcnow().isoformat()),
        )


def _parse_results(html: str) -> list[dict]:
    """Extract cert records using Certipedia's detail-link URL patterns as anchors.

    Two URL patterns exist on the page:
      /certificates/{cert_number_encoded}?locale=en
      /quality_marks/{id}?locale=en&certificate_number={cert_number_encoded}
    Walking backwards from each link gives the row text (company, country, standard).
    """
    if re.search(r"found\s+0\s+results", html, re.I):
        return []

    link_re = re.compile(
        r'href="/(certificates)/([^"?#]+)[^"]*"'
        r'|href="/(quality_marks)/[^"]*certificate_number=([^"&#]+)[^"]*"',
        re.I,
    )

    records: list[dict] = []
    prev_end = 0

    for m in link_re.finditer(html):
        chunk = html[prev_end : m.start()]
        prev_end = m.end()

        if m.group(1):  # /certificates/{number}
            raw = m.group(2)
        else:  # /quality_marks/...?certificate_number=...
            raw = m.group(4) or ""

        cert_number = unquote_plus(raw.replace("%252F", "%2F")).strip()
        if not cert_number or _DEMO_ID.match(cert_number):
            continue

        # Strip HTML tags from surrounding chunk to get readable text
        text = re.sub(r"<[^>]+>", " ", chunk)
        text = re.sub(r"&#\d+;|&[a-z]+;", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        text = text[-500:]  # closest text to the link

        std_m = _STD_RE.search(text)
        standard = std_m.group(0).strip() if std_m else ""
        country = "India" if _INDIA_RE.search(text) else ""

        records.append({"cert_number": cert_number, "standard": standard,
                        "country": country, "text": text})

    seen: set[str] = set()
    return [r for r in records if not (r["cert_number"] in seen or seen.add(r["cert_number"]))]


def search(company_name: str) -> list[dict] | None:
    """Search Certipedia for a company name. Returns records, [] if none, None on network error."""
    query = company_name.strip()
    if not query:
        return []
    cached = _get_cache(query)
    if cached is not None:
        return cached

    _throttle()
    try:
        resp = httpx.get(
            _SEARCH_URL,
            params={"locale": "en", "q": query},
            headers={"User-Agent": UA},
            timeout=15,
            follow_redirects=True,
        )
        resp.raise_for_status()
    except Exception:
        return None  # treat as unverifiable, never mismatch

    results = _parse_results(resp.text)
    _set_cache(query, results)
    return results


def check(supplier_name: str, cert_number: str = "", standard: str = "") -> dict | None:
    """
    Look up a supplier on Certipedia (TÜV Rheinland management-system certs).
    Returns {"found": True, "cert_number": ..., "standard": ..., "note": ...},
            {"found": False}, or None on network error.

    Not-found is NOT a mismatch — the cert may be from a different certification body.
    """
    results = search(supplier_name)
    if results is None:
        return None

    num_norm = re.sub(r"[\s/\-]", "", cert_number.lower())

    def _std_key(s: str) -> str:
        """ISO 9001, ISO 9001:2015, and ISO 9001:2008 all share key '9001'."""
        m = re.search(r"\b(\d{4,5})\b", s or "")
        return m.group(1) if m else re.sub(r"\D", "", s or "")

    std_key = _std_key(standard or "")

    for r in results:
        r_num = re.sub(r"[\s/\-]", "", r["cert_number"].lower())

        # Certificate number match (highest confidence)
        if num_norm and r_num and (num_norm in r_num or r_num in num_norm):
            return {
                "found": True,
                "cert_number": r["cert_number"],
                "standard": r["standard"],
                "note": (f"Verified on TÜV Rheinland Certipedia: {r['cert_number']}"
                         + (f" ({r['standard']})" if r["standard"] else "")),
            }

        # Standard match — only trust when the result is from India (or no country info)
        r_std_key = _std_key(r["standard"])
        if std_key and r_std_key and std_key == r_std_key and r.get("country", "").lower() in ("india", ""):
            return {
                "found": True,
                "cert_number": r["cert_number"],
                "standard": r["standard"],
                "note": f"Found on TÜV Rheinland Certipedia: {r['cert_number']} for {r['standard']}",
            }

    return {"found": False}
