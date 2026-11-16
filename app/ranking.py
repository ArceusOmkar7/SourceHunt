"""Deterministic scoring (0-100): location 20, capability match 40, certificates 40.

Rule-based on purpose: the score must be repeatable and explainable, so the LLM never
decides who ranks first. Capacity, lead time and price are not scored; nobody knows them
until the supplier answers an RFQ.
"""
import json
import re

from .certs import kind_of
from .db import connect
from .models import OrderRequest
from .store import get_supplier, run_supplier_ids
from .text import norm_name

CITY_ALIASES = {"baroda": "vadodara", "bombay": "mumbai", "bangalore": "bengaluru",
                "madras": "chennai", "calcutta": "kolkata", "gurgaon": "gurugram", "poona": "pune"}
NEARBY = {
    "vadodara": {"makarpura", "waghodia", "vaghodia", "savli", "padra", "halol", "karjan",
                 "dabhoi", "ranoli", "nandesari"},
}
_STOPWORDS = {"the", "and", "for", "with", "from", "pvt", "ltd"}


def _canon(city: str | None) -> str:
    c = norm_name(city or "")
    return CITY_ALIASES.get(c, c)


def location_status(supplier: dict, order: OrderRequest) -> str:
    if order.location_mode == "any" or not order.city:
        return "any"
    want = _canon(order.city)
    got = norm_name(supplier.get("city") or "")
    for alias, canon in CITY_ALIASES.items():
        got = got.replace(alias, canon)
    if not got:
        return "unknown"
    if want in got:
        return "match"
    if any(n in got for n in NEARBY.get(want, ())):
        return "nearby"
    if order.state and norm_name(supplier.get("state") or "") == norm_name(order.state):
        return "state"
    return "other"


_LOC_POINTS = {"match": 20, "nearby": 17, "state": 8, "unknown": 5, "other": 0, "any": 10}


def cert_key(text: str) -> str:
    t = text.lower()
    if re.search(r"\bbis\b|\bisi\b|cm/?l", t):
        return "bis"
    m = re.search(r"\b(\d{4,5})\b", t)
    return m.group(1) if m else re.sub(r"[^a-z0-9]", "", t)


def _cert_credit(cert: dict) -> float:
    if cert["status"] == "verified":
        return 1.0
    if cert["status"] == "mismatch":
        return 0.0
    if cert["issuer_accredited"] == 1:
        return 0.6
    return 0.45 if cert["number"] else 0.35


def _capability(supplier: dict, order: OrderRequest) -> tuple[float, str]:
    text = " ".join([supplier["name"], *(f["value"] for f in supplier["facts"]
                                          if f["field"] in ("product", "process", "material", "equipment"))]).lower()
    terms = [*order.search_terms(), *(x for x in (order.material, order.process) if x)]
    best, best_term = 0.0, ""
    for term in terms:
        toks = [t for t in re.findall(r"[a-z0-9]+", term.lower()) if len(t) >= 3 and t not in _STOPWORDS]
        if not toks:
            continue
        cov = sum(t in text for t in toks) / len(toks)
        if cov > best:
            best, best_term = cov, term
    return 40 * best, best_term


def _certs(supplier: dict, required: list[str]) -> tuple[float, list[str]]:
    certs = supplier["certifications"]
    notes = []
    if required:
        credits = []
        for req in required:
            key = cert_key(req)
            best = max((_cert_credit(c) for c in certs if cert_key(c["standard"]) == key), default=0.0)
            credits.append(best)
            notes.append(f"{req}: {'missing' if best == 0 else f'credit {best:.2f}'}")
        return 40 * sum(credits) / len(credits), notes
    credits = sorted((_cert_credit(c) for c in certs if kind_of(c["standard"]) != "other"), reverse=True)[:3]
    return 40 * min(1.0, sum(credits) / 2), notes


def score_supplier(supplier: dict, order: OrderRequest, required: list[str]) -> dict:
    loc = location_status(supplier, order)
    cap_pts, cap_term = _capability(supplier, order)
    cert_pts, cert_notes = _certs(supplier, required)
    loc_pts = _LOC_POINTS[loc]
    excluded = order.location_mode == "strict" and loc not in ("match", "nearby")
    return {
        "total": round(loc_pts + cap_pts + cert_pts, 1),
        "excluded": excluded,
        "location": {"status": loc, "points": loc_pts},
        "capability": {"points": round(cap_pts, 1), "best_match": cap_term or None},
        "certificates": {"points": round(cert_pts, 1), "required": required, "notes": cert_notes},
        "unknown_until_rfq": ["capacity", "lead_time", "price"],
    }


def rank_run(run_id: int, order: OrderRequest, required: list[str]) -> list[dict]:
    """Score every supplier of the run, persist, and return them best first (excluded last)."""
    rows = []
    for sid in run_supplier_ids(run_id):
        sup = get_supplier(sid)
        rows.append({"supplier_id": sid, "supplier": sup, **score_supplier(sup, order, required)})
    rows.sort(key=lambda r: (r["excluded"], -r["total"],
                              -sum(_cert_credit(c) for c in r["supplier"]["certifications"])))
    rank = 0
    with connect() as c:
        for r in rows:
            r["rank"] = None if r["excluded"] else (rank := rank + 1)
            c.execute("UPDATE run_suppliers SET score=?, rank=?, breakdown=? WHERE run_id=? AND supplier_id=?",
                      (r["total"], r["rank"], json.dumps({k: r[k] for k in (
                          "location", "capability", "certificates", "excluded", "unknown_until_rfq")}),
                       run_id, r["supplier_id"]))
    return rows
