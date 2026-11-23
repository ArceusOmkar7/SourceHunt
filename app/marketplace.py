"""Indexed marketplace discovery. Listing snippets are leads, never verified certificates.

Searches IndiaMART, TradeIndia and ExportersIndia through the existing search
provider; it does not crawl platform pages or retrieve gated seller contacts.
"""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from .exa_client import search
from .models import OrderRequest
from .orders import CITY_STATE
from .supply import matching_listing
from .text import domain_of, norm_name

PLATFORMS = {"indiamart.com": "IndiaMART", "tradeindia.com": "TradeIndia",
             "exportersindia.com": "ExportersIndia"}

# First path segments that are IndiaMART's own sections, not a seller's storefront.
_SECTIONS = {
    "proddetail", "products", "impcat", "company", "cgi", "search", "paid", "seller", "go", "blog",
    "help", "terms-of-use", "about-us", "news", "city", "cities", "tradeshow", "leads", "buyer",
    "mobile", "mp", "kyc", "export", "import", "ask-ai", "wishlist", "pricing", "login", "sell",
}


def storefront_name(url: str) -> str | None:
    """Company name from an IndiaMART storefront address such as indiamart.com/acme-steels/aboutus.html."""
    if domain_of(url) != "indiamart.com":
        return None
    parts = [s for s in urlparse(url).path.split("/") if s]
    if not parts:
        return None
    slug = parts[0]
    if "." in slug or slug.lower() in _SECTIONS or len(slug) < 5 or slug.isdigit():
        return None
    return slug.replace("-", " ").title()


def seller_name(url: str, title: str = "") -> str | None:
    host = domain_of(url)
    if host == "indiamart.com":
        return storefront_name(url)
    if host not in PLATFORMS:
        return None
    parts = [p for p in urlparse(url).path.split("/") if p]
    if not parts:
        return None
    slug = parts[0].lower()
    if host == "tradeindia.com":
        # Product titles explicitly name the seller after a pipe. Category pages
        # and product names alone cannot identify the seller.
        if slug == "products":
            name = title.rsplit("|", 1)[-1].strip() if "|" in title else ""
            return name if 4 <= len(name) <= 100 and not re.search(r"price|suppliers|manufacturers", name, re.I) else None
        if not re.search(r"-\d+$", slug):
            return None
        slug = re.sub(r"-\d+$", "", slug)
    elif slug in _SECTIONS | {"product-detail", "indian-suppliers", "foreign-suppliers", "search.php", "industry", "manufacturers", "business-directory"} or slug.replace("-", " ") in CITY_STATE:
        return None
    if "." in slug or len(slug) < 5 or slug.isdigit():
        return None
    return slug.replace("-", " ").title()


def certification_hints(snippet: str) -> list[str]:
    """Only explicit management standard mentions; no status, issuer or number inferred."""
    if re.search(r"\b(?:not|non)[ -]certified|no certification", snippet, re.I):
        return []
    return list(dict.fromkeys("ISO " + m[0] + (":" + m[1] if m[1] else "")
        for m in re.findall(r"\bISO\s*(9001|14001|45001|50001|27001|13485|22000)\b(?:\s*[:\-]\s*(\d{4}))?", snippet, re.I)))


def marketplace_leads(order: OrderRequest, limit: int = 8) -> list[dict]:
    """Round-robin coverage across platforms, with one bounded query per product/platform."""
    place = " ".join(x for x in (order.city, order.state) if x)
    names: dict[str, dict] = {}

    def lookup(domain: str, term: str) -> list[dict]:
        try:
            return search(f"site:{domain} {term} manufacturer {place}".strip(), objective=(
                f"Find named seller profiles or product listings on {domain} for {term} in {place or 'India'}. "
                "Prioritize listings with published supply ability, minimum order, delivery time, or ISO certifications. "
                "Exclude category lists."))
        except Exception:
            return []

    for term in order.search_terms()[:2]:
        with ThreadPoolExecutor(max_workers=3) as pool:
            groups = list(pool.map(lambda domain: lookup(domain, term), PLATFORMS))
        # Interleave results so the first platform cannot fill every lead slot.
        for i in range(max((len(hits) for hits in groups), default=0)):
            for domain, hits in zip(PLATFORMS, groups):
                if i >= len(hits):
                    continue
                h = hits[i]
                # A search provider can return off-domain results despite site:.
                if domain_of(h["url"]) != domain:
                    continue
                name = seller_name(h["url"], h.get("title", ""))
                if not name:
                    continue
                key = norm_name(name)
                evidence = {"platform": PLATFORMS[domain], "url": h["url"],
                            "certification_hints": certification_hints(h.get("certification_excerpt", "") + " " + h.get("snippet", ""))}
                path = urlparse(h["url"]).path
                title = h.get("title", "").split("|", 1)[0].strip()
                if re.search(r"\.(?:html?|php)$", path, re.I) and matching_listing(title, order.search_terms()):
                    evidence["supply_figures"] = [{**f, "product": title[:160]} for f in h.get("supply_figures", [])]
                if key in names:
                    if evidence not in names[key]["sources"]:
                        names[key]["sources"].append(evidence)
                elif len(names) < limit * 3:
                    names[key] = {"name": name, "city": order.city, "sources": [evidence]}
        if sum(any(s["certification_hints"] for s in lead["sources"]) for lead in names.values()) >= min(3, limit):
            break
    return sorted(names.values(), key=lambda lead: not any(s["certification_hints"] for s in lead["sources"]))[:limit]


def record_hints(supplier_id: int, leads: list[dict]) -> int:
    """Attach listing claims only after the supplier's own site establishes its identity."""
    from .db import connect, now
    from .store import get_supplier
    supplier = get_supplier(supplier_id)
    if not supplier:
        return 0
    compact = lambda name: norm_name(name).replace(" ", "")
    identity = compact(supplier["name"])
    count = 0
    with connect() as c:
        for lead in leads:
            if not identity or identity != compact(lead["name"]):
                continue
            for source in lead.get("sources", []):
                if domain_of(source.get("url", "")) not in PLATFORMS:
                    continue
                for standard in source.get("certification_hints", []):
                    if not re.fullmatch(r"ISO (?:9001|14001|45001|50001|27001|13485|22000)(?::\d{4})?", standard):
                        continue
                    if c.execute("SELECT 1 FROM certifications WHERE supplier_id=? AND standard=?", (supplier_id, standard)).fetchone():
                        continue
                    count += c.execute("INSERT OR IGNORE INTO certifications (supplier_id, standard, source_url, observed_at, method, note) VALUES (?, ?, ?, ?, 'marketplace_index', ?)",
                        (supplier_id, standard, source["url"], now(),
                         f"Indexed {source['platform']} listing mentions {standard}. This may be outdated; no certificate number, issuer or current validity was confirmed.")).rowcount
    return count
