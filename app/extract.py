"""Turn a supplier's website text into structured claims.

Two focused LLM calls beat one big one on a small local model: with a single combined schema,
qwen3.5:4b returned no certificates at all for a page that listed three. Everything the model
returns is then checked against the page text, so it cannot invent a number or an issuer.
"""
import re

from .certs import BIS_LICENCE_NUMBER, NOT_A_CERT, kind_of
from .llm import structured
from .models import CertList, SupplierExtraction, SupplierFacts
from .orders import CITY_STATE
from .text import norm_number, strip_accents

FACTS_SYSTEM = (
    "You read the text of a company website and extract facts about the company. Use only what the "
    "text states and leave a field empty if it is not stated. Fill every field you can: company_name, "
    "city, state, phone and email as written in the address or contact lines (usually near the top); "
    "products: what it makes; materials: steel grades and materials; equipment: machines, mills and "
    "in-house test labs; capacity_claim: the stated production capacity. Set is_manufacturer to "
    "false for directories, marketplaces, news and government pages."
)
CERTS_SYSTEM = (
    "List every quality certificate, product licence and accreditation the company says it holds (ISO "
    "standards, BIS/ISI licences, NABL, IATF, CE...). Do NOT list tax or business registrations such as "
    "GST, PAN, Import Export Code, CIN or MSME/Udyam. One entry per certificate. Copy numbers and "
    "issuers exactly as written; leave them empty if not stated."
)
_CERT_HINT = re.compile(r"iso|bis\b|isi\b|nabl|iatf|as\s?9100|certif|licen[cs]e|accredit", re.I)


def extract_supplier(text: str, url: str) -> SupplierExtraction | None:
    facts = structured(SupplierFacts, FACTS_SYSTEM, f"URL: {url}\n\nWEBSITE TEXT:\n{text}")
    if facts is None:
        return None
    certs = []
    if facts.is_manufacturer and _CERT_HINT.search(text):
        found = structured(CertList, CERTS_SYSTEM, text)
        certs = found.certifications if found else []
    return ground(SupplierExtraction(**facts.model_dump(), certifications=certs), text)


def ground(ex: SupplierExtraction, text: str) -> SupplierExtraction:
    """Fix obvious slips and drop anything not in the page: numbers and issuers must appear in it."""
    flat = norm_number(text)
    low = strip_accents(text).lower()
    # Contact actions must only use details actually published in the source text.
    emails = re.findall(r"[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9.-]*[A-Z0-9])?\.[A-Z]{2,}", text, re.I)
    ex.email = next((e for e in emails if ex.email and e.casefold() == ex.email.casefold()), None)
    if not ex.email and emails:
        ex.email = emails[0]
    digits = lambda value: re.sub(r"\D", "", value)
    published_phones = re.findall(r"(?<!\w)\+?\d[\d ()\t.-]{5,}\d(?!\w)", text)
    if ex.phone:
        wanted = digits(ex.phone)
        ex.phone = ex.phone if 7 <= len(wanted) <= 15 and any(
            wanted == digits(p) for p in published_phones) else None
    kept, seen = [], set()
    for c in ex.certifications:
        if not c.standard or not c.standard.strip() or NOT_A_CERT.search(c.standard):
            continue
        if not c.number:  # small models often leave a licence number inside the title
            m = BIS_LICENCE_NUMBER.search(c.standard)
            if m:
                c.number = m.group(0)
                c.standard = "BIS licence"
        n = norm_number(c.number)
        if c.number and (len(n) < 5 or n not in flat):
            c.number = None
        if c.number and kind_of(c.standard) == "bis" and not BIS_LICENCE_NUMBER.search(c.number):
            c.scope = c.scope or c.number  # e.g. "IS 1786:2008": the standard met, not a licence number
            c.number = None
        if c.issuer and strip_accents(c.issuer).lower() not in low:
            c.issuer = None
        c.number = c.number or None
        c.issuer = c.issuer or None
        key = (c.standard.strip().lower(), norm_number(c.number))
        if key in seen:
            continue
        seen.add(key)
        kept.append(c)
    ex.certifications = kept
    if not ex.city:  # the model skipped the address; look for a known city in the header area
        head = strip_accents(text[:800]).lower()
        hits = [(m.start(), city) for city in CITY_STATE if (m := re.search(rf"\b{city}\b", head))]
        if hits:
            city = min(hits)[1]
            ex.city, ex.state = city.title(), ex.state or CITY_STATE[city]
    return ex
