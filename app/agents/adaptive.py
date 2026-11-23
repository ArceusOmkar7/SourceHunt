"""Feedback-driven, bounded search recovery. Location changes require a separate user decision."""
from ..config import settings
from ..db import log_event
from ..llm import structured
from ..models import OrderRequest, ProductNames
from ..ranking import score_supplier
from ..runs import save_meta
from ..store import get_supplier, run_supplier_ids
from ..text import domain_of
from . import discovery


def assess(run_id: int, order: OrderRequest) -> dict:
    relevant, in_area = 0, 0
    for sid in run_supplier_ids(run_id):
        # Matching a material or process alone is not a product match.
        product_order = order.model_copy(update={"material": None, "process": None})
        result = score_supplier(get_supplier(sid), product_order, [])
        if not result["excluded"]:
            in_area += 1
            # At least half the capability score, not a certificate count or an LLM verdict.
            if result["capability"]["points"] >= 20:
                relevant += 1
    target = max(1, min(settings.adaptive_min_suppliers, settings.max_suppliers_per_run))
    return {"relevant": relevant, "in_area": in_area, "target": target,
            "weak": relevant < target,
            "reason": "too_few_local" if in_area < target else "weak_product_match"}


def alternative_terms(order: OrderRequest) -> list[str]:
    terms = order.search_terms()
    if settings.use_agents:
        try:
            result = structured(ProductNames,
                "Suggest up to 3 equivalent Indian industrial catalogue names for the requested product. "
                "Preserve material, grade, process and use; do not suggest broader product categories, "
                "substitute products, locations, or search instructions. Return names only.",
                f"Product: {order.product}; existing names: {order.product_terms}; "
                f"material: {order.material}; process: {order.process}")
            terms.extend(result.names[:3] if result else [])
        except Exception:
            pass  # Search recovery must work even when term generation is unavailable.
    clean = {}
    for term in terms:
        term = " ".join(term.split())[:120]
        if term and not any(c in term for c in ("\n", ":", '"')):
            clean.setdefault(term.casefold(), term)
    return list(clean.values()) or [order.product[:120]]


def run_adaptive(run_id: int, order: OrderRequest) -> dict:
    before = assess(run_id, order)
    report = {"before": before, "after": before, "attempts": [], "pages_read": 0,
              "outcome": "sufficient", "location_changed": False, "expansion_offer": None}
    if not settings.adaptive_search_enabled:
        report["outcome"] = "disabled"
        save_meta(run_id, adaptive_search=report)
        return report
    if not before["weak"]:
        save_meta(run_id, adaptive_search=report)
        log_event(run_id, "adaptive", f"Shortlist sufficient: {before['relevant']} relevant suppliers; no extra searches.")
        return report
    # A missing location is not permission to issue a geographically broader query.
    if not order.city and order.location_mode == "strict":
        report["outcome"] = "needs_location"
        save_meta(run_id, adaptive_search=report)
        return report
    log_event(run_id, "adaptive", f"Shortlist weak: {before['relevant']}/{before['target']} relevant suppliers. "
              f"Trying alternative terms within {order.city}; keeping the location scope unchanged.")
    terms = alternative_terms(order)
    order = order.model_copy(update={"product_terms": list(dict.fromkeys([*order.product_terms, *terms]))})
    save_meta(run_id, order=order.model_dump())
    seen_domains = {domain_of(get_supplier(sid)["website"]) for sid in run_supplier_ids(run_id)}
    start_count = len(run_supplier_ids(run_id))
    page_budget = max(0, settings.adaptive_max_pages)
    seen_queries = set()
    for i in range(max(0, settings.adaptive_max_queries)):
        quality = assess(run_id, order)
        if not quality["weak"] or report["pages_read"] >= page_budget:
            break
        # Prefer alternative terminology; use observed weakness to choose a different strategy.
        term = terms[(i + 1) % len(terms)]
        strategies = ("address", "catalogue", "capability", "quality") if quality["reason"] == "too_few_local" else ("capability", "catalogue", "address", "quality")
        strategy = strategies[i % len(strategies)]
        suffix = {"catalogue": "manufacturer official website products",
                  "address": "manufacturer factory address contact",
                  "capability": "supplier manufacturing capabilities",
                  "quality": "manufacturer quality certifications"}[strategy]
        place = " ".join(x for x in (order.city, order.state) if x) if order.location_mode == "strict" else "India"
        specs = " ".join(x for x in (order.material, order.process) if x)
        location = f'"{order.city}" {order.state or ""}' if order.location_mode == "strict" else "India"
        query = f'{term} {specs} {location} {suffix}'.strip()
        if query.casefold() in seen_queries:
            continue
        seen_queries.add(query.casefold())
        attempt = {"term": term, "strategy": strategy, "query": query, "reason": quality["reason"],
                   "before": quality["relevant"], "after": quality["relevant"], "pages_read": 0}
        report["attempts"].append(attempt)
        log_event(run_id, "adaptive", f"Attempt {len(report['attempts'])}: {strategy} search for {term!r} in {place}.")
        try:
            hits = discovery._search_raw(query)
            for hit in hits:
                if report["pages_read"] >= page_budget or not assess(run_id, order)["weak"]:
                    break
                domain = domain_of(hit["url"])
                if not domain or domain in seen_domains:
                    continue
                seen_domains.add(domain)  # Failed pages also consume budget; never loop on a bad site.
                report["pages_read"] += 1
                attempt["pages_read"] += 1
                discovery._analyze(run_id, hit["url"], candidate_limit=start_count + page_budget)
        except Exception:
            attempt["error"] = "search_unavailable"
            log_event(run_id, "adaptive", "Search provider unavailable for this strategy; retained existing results.")
        attempt["after"] = assess(run_id, order)["relevant"]
        save_meta(run_id, adaptive_search=report)
    report["after"] = assess(run_id, order)
    unavailable = bool(report["attempts"]) and all(a.get("error") for a in report["attempts"])
    report["outcome"] = "unavailable" if unavailable else "exhausted" if report["after"]["weak"] else "recovered"
    if report["after"]["weak"] and not unavailable and order.location_mode == "strict":
        count = report['after']['relevant']
        report["expansion_offer"] = {"status": "pending", "scope": "india", "city": order.city,
            "message": f"Only {count} relevant supplier{' was' if count == 1 else 's were'} found in the requested area. "
                       "Would you like to search across India, with your city ranked first?"}
    save_meta(run_id, adaptive_search=report)
    log_event(run_id, "adaptive", f"Adaptive search {report['outcome']}: {report['after']['relevant']} relevant suppliers, "
              f"{len(report['attempts'])} extra queries, {report['pages_read']} sites checked. Location unchanged.")
    return report
