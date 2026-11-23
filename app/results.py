import json

from .config import settings
from .db import connect
from .runs import events, get_run, load_meta
from .store import get_supplier
from .text import norm_name

_CERT_FIELDS = ("id", "standard", "number", "issuer", "status", "issuer_accredited", "method", "note",
                "checked_at", "source_url", "expiry", "scope")


def build_results(run_id: int) -> dict | None:
    run = get_run(run_id)
    if not run:
        return None
    meta = load_meta(run_id)
    with connect() as c:
        rows = c.execute("SELECT * FROM run_suppliers WHERE run_id=?", (run_id,)).fetchall()
    suppliers = []
    listings = {}
    for lead in meta.get("marketplace_leads", []):
        key = norm_name(lead["name"]).replace(" ", "")
        if key:
            listings.setdefault(key, []).extend(lead.get("sources", []))
    for r in rows:
        sup = get_supplier(r["supplier_id"])
        facts: dict[str, list] = {}
        for f in sup["facts"]:
            facts.setdefault(f["field"], []).append({"value": f["value"], "tag": f["tag"]})
        figures = [{"field": f["field"].removeprefix("supply_"), "value": f["value"],
                    "source": "Company website", "url": f["source_url"]}
                   for f in sup["facts"] if f["field"].startswith("supply_")]
        identity = norm_name(sup["name"]).replace(" ", "")
        for source in listings.get(identity, []):
            figures.extend({**f, "source": source["platform"], "url": source["url"]}
                           for f in source.get("supply_figures", []))
        suppliers.append({
            "supplier_id": sup["id"], "name": sup["name"], "city": sup["city"], "state": sup["state"],
            "website": sup["website"], "phone": sup["phone"], "email": sup["email"],
            "contact_source_url": sup["website"], "rank": r["rank"], "score": r["score"],
            "breakdown": json.loads(r["breakdown"]) if r["breakdown"] else None,
            "facts": facts,
            "supply_figures": figures,
            "certifications": [{k: c[k] for k in _CERT_FIELDS} for c in sup["certifications"]],
            "manual_followups": [c["note"] for c in sup["certifications"] if c["method"] in ("bis_manual", "nabl_manual")],
            "rfq": r["rfq"],
        })
    ranked = sorted((s for s in suppliers if s["rank"] is not None), key=lambda s: s["rank"])
    return {
        "run": {k: run[k] for k in ("id", "status", "error", "order_text", "created_at", "finished_at")},
        "order": meta.get("order"),
        "required_certifications": meta.get("required", []),
        "qco_matches": meta.get("qco", []),
        "recommendation": meta.get("recommendation"),
        "suppliers": ranked[:settings.max_suppliers_per_run],
        "excluded_by_location": len(suppliers) - len(ranked),
        "events": events(run_id),
        "marketplace_leads": meta.get("marketplace_leads", []),
        "adaptive_search": meta.get("adaptive_search"),
    }


def render_text(res: dict) -> str:
    """Plain-text summary for the CLI."""
    lines = [f"Run {res['run']['id']} [{res['run']['status']}]: {res['run']['order_text']}"]
    rec = res.get("recommendation")
    if rec:
        lines += ["", "RECOMMENDATION", rec["text"]]
        lines += [f"  - {c}" for c in rec["caveats"]]
    for s in res["suppliers"]:
        lines += ["", f"#{s['rank']} {s['name']} - {s['city'] or 'city unknown'} - score {s['score']}",
                  f"   {s['website']}"]
        for c in s["certifications"]:
            lines.append(f"   [{c['status']:<12}] {c['standard']} {c['number'] or ''} "
                         f"(issuer: {c['issuer'] or 'n/a'}) {('- ' + c['note']) if c['note'] else ''}")
    if res["excluded_by_location"]:
        lines.append(f"\n{res['excluded_by_location']} supplier(s) excluded: outside the requested location.")
    return "\n".join(lines)
