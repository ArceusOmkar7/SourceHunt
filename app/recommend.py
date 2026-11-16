"""Final recommendation: code decides who is best, the LLM only explains the decision."""
import json

from .config import settings
from .llm import get_llm
from .models import OrderRequest

SYSTEM = (
    "You advise a buyer on which manufacturer to contact first. Write 4 to 6 plain sentences: name the "
    "recommended supplier and why (location, certificates and whether each is verified or only claimed), "
    "then mention the runner-up briefly. Use ONLY the facts in the JSON. Never invent certificates, "
    "numbers, capacity, prices or lead times. Do not call anything verified unless its status is verified."
)


def _brief(row: dict) -> dict:
    s = row["supplier"]
    return {
        "name": s["name"], "city": s["city"], "website": s["website"], "score": row["total"],
        "location_match": row["location"]["status"],
        "certificates": [{"standard": c["standard"], "number": c["number"] or None, "issuer": c["issuer"],
                          "status": c["status"], "checked_by": c["method"], "note": c["note"]}
                         for c in s["certifications"]],
    }


def caveats(top: dict | None, qco: list[dict]) -> list[str]:
    out = ["Capacity, lead time and price are unknown until the supplier replies to an RFQ."]
    if qco:
        q = qco[0]
        out.append(f"This product may be under a BIS Quality Control Order ({q['product']}, "
                   f"{q['indian_standard'] or 'IS no. not listed'}); confirm on the BIS website.")
    if top:
        certs = top["supplier"]["certifications"]
        claimed = [c for c in certs if c["status"] == "claimed"]
        if claimed:
            n = len(claimed)
            out.append(f"{n} certificate of the top supplier is a claim only, not verified." if n == 1
                       else f"{n} certificates of the top supplier are claims only, not verified.")
        for c in certs:
            if c["method"] in ("bis_manual", "nabl_manual"):
                line = f"Manual check needed: {c['note']}"
                if line not in out:
                    out.append(line)
        if top["location"]["status"] == "unknown":
            out.append("The supplier's location could not be confirmed from its website.")
    return out


def _template(order: OrderRequest, best: dict, runners: list[dict]) -> str:
    s = best["supplier"]
    def label(c: dict) -> str:
        by_you = c["status"] == "verified" and str(c["method"] or "").startswith("manual_")
        return "verified by you" if by_you else c["status"]

    certs = ", ".join(f"{c['standard']} ({label(c)})" for c in s["certifications"]) or "no certificates found"
    text = (f"{s['name']} ({s['city'] or 'location unknown'}) is the best match for {order.product}, "
            f"scoring {best['total']}/100. Certificates: {certs}.")
    if runners:
        text += f" Runner-up: {runners[0]['supplier']['name']} ({runners[0]['total']}/100)."
    return text


def build_recommendation(order: OrderRequest, ranked: list[dict], qco: list[dict], use_llm: bool = True) -> dict:
    eligible = [r for r in ranked if not r["excluded"]]
    if not eligible:
        return {"best_supplier_id": None, "runners_up": [], "source": "none",
                "text": "No suppliers matching the location were found.", "caveats": caveats(None, qco)}
    best, runners = eligible[0], eligible[1:3]
    text, source = None, "template"
    if use_llm and settings.use_agents:
        try:
            payload = json.dumps({"order": order.product, "city": order.city,
                                  "recommended": _brief(best), "runners_up": [_brief(r) for r in runners]})
            resp = get_llm(0.2).invoke([("system", SYSTEM), ("user", payload)])
            text = resp.content.strip() if isinstance(resp.content, str) else None
            source = "llm" if text else "template"
        except Exception:
            text = None
    return {"best_supplier_id": best["supplier_id"], "runners_up": [r["supplier_id"] for r in runners],
            "source": source, "text": text or _template(order, best, runners), "caveats": caveats(best, qco)}
