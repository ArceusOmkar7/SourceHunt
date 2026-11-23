"""Discovery agent: finds manufacturers for the order and saves their claimed capabilities."""
from langchain.agents import create_agent
from langchain_core.tools import tool

from ..config import settings
from ..db import log_event
from ..exa_client import ExaUnavailable, is_blocked, read_page, search
from ..extract import extract_supplier
from ..leads import leads_for
from ..llm import get_llm
from ..marketplace import marketplace_leads, record_hints
from ..models import OrderRequest
from ..runs import load_meta, save_meta
from ..text import norm_name
from ..supply import company_supply
from ..store import link_run, run_supplier_ids, upsert_supplier

PROMPT = (
    "You find Indian manufacturers for a buyer. Loop: call search_suppliers with a query that has "
    "the product, the city and the word manufacturer, then call analyze_supplier_site on promising "
    "company websites from the results. Use different product names in different queries. Never "
    "analyze marketplaces or directories. When a tool says LIMIT REACHED, or you have analyzed "
    "enough sites, stop and reply with one short sentence."
)


def order_brief(order: OrderRequest) -> str:
    parts = [f"Buyer needs: {order.product}."]
    if order.product_terms:
        parts.append(f"Other names: {', '.join(order.product_terms)}.")
    if order.city or order.state:
        if order.location_mode == "strict":
            parts.append(f"Location: {', '.join(x for x in (order.city, order.state) if x)}.")
        else:
            parts.append(f"Location: across India; {order.city or order.state} is a ranking preference, not a search restriction.")
    for label, v in (("Material", order.material), ("Process", order.process), ("Notes", order.notes)):
        if v:
            parts.append(f"{label}: {v}.")
    parts.append(f"Find up to {settings.max_suppliers_per_run} manufacturers.")
    return " ".join(parts)


def _search_raw(query: str) -> list[dict]:
    return [r for r in search(query) if not is_blocked(r["url"])]


def _search(query: str) -> str:
    try:
        results = _search_raw(query)
    except ExaUnavailable as e:
        return f"ERROR: {e}"
    except Exception as e:
        return f"ERROR: search failed: {e}"
    if not results:
        return "No usable results (marketplaces and directories are skipped). Try different words."
    return "\n".join(f"{i}. {r['title']} | {r['url']} | {r['snippet'][:150]}" for i, r in enumerate(results, 1))


def _analyze(run_id: int, url: str, *, candidate_limit: int | None = None) -> str:
    if is_blocked(url):
        return "SKIPPED: marketplace and directory pages are not read."
    if len(run_supplier_ids(run_id)) >= (candidate_limit if candidate_limit is not None else settings.max_suppliers_per_run):
        return "LIMIT REACHED: enough suppliers found. Stop and give your final answer."
    try:
        text = read_page(url)
    except ExaUnavailable as e:
        return f"ERROR: {e}"
    except Exception as e:
        return f"ERROR: could not read page: {e}"
    if not text:
        return "ERROR: the page returned no text."
    ex = extract_supplier(text, url)
    if ex is None:
        return "ERROR: could not extract facts from this page."
    if not ex.is_manufacturer:
        return "SKIPPED: not a manufacturer's own website."
    sid = upsert_supplier(ex, url, supply_figures=company_supply(text, url))
    record_hints(sid, load_meta(run_id).get("marketplace_leads", []))
    if not link_run(run_id, sid):
        return f"ALREADY ANALYSED: {ex.company_name}"
    msg = (f"SAVED supplier #{sid}: {ex.company_name or url} ({ex.city or 'city unknown'}), "
           f"{len(ex.certifications)} certificate claim(s)")
    log_event(run_id, "discovery", msg)
    return msg


def _found(run_id: int) -> str:
    ids = run_supplier_ids(run_id)
    return f"{len(ids)} of {settings.max_suppliers_per_run} suppliers saved so far."


def build_tools(run_id: int) -> list:
    @tool
    def search_suppliers(query: str) -> str:
        """Search the web for manufacturers. Put the product, the city and the word manufacturer in the query. Returns numbered results with title, url and snippet."""
        return _search(query)

    @tool
    def analyze_supplier_site(url: str) -> str:
        """Read one company website (pass a url from search_suppliers), extract its products, grades and certificates, and save it as a candidate supplier."""
        return _analyze(run_id, url)

    @tool
    def list_found_suppliers() -> str:
        """Say how many suppliers have been saved so far in this search."""
        return _found(run_id)

    return [search_suppliers, analyze_supplier_site, list_found_suppliers]


def _lead_urls(order: OrderRequest, extra: list[dict] = (), limit_searches: int = 5) -> list[str]:
    urls, searched = [], 0
    for lead in [*leads_for(order), *extra]:
        if lead.get("website"):
            urls.append(lead["website"])
        elif searched < limit_searches:
            searched += 1
            try:
                hits = _search_raw(f"{lead['name']} {lead.get('city') or ''}".strip())
            except Exception:
                continue
            if hits:
                # Avoid treating an unrelated high-ranked result as this seller.
                tokens = set(norm_name(lead["name"]).split())
                def plausible(hit):
                    text = norm_name(hit.get("title", "") + " " + hit["url"].split("/")[2].replace(".", " ").replace("-", " "))
                    compact = norm_name(lead["name"]).replace(" ", "")
                    return tokens and (tokens <= set(text.split()) or
                                       len(compact) >= 5 and compact in text.replace(" ", ""))
                matched = next((h for h in hits if plausible(h)), None)
                if matched:
                    urls.append(matched["url"])
    return urls


def fallback_discovery(run_id: int, order: OrderRequest) -> None:
    place = " ".join(x for x in (order.city, order.state) if x) if order.location_mode == "strict" else "India"
    for term in order.search_terms()[:3]:
        try:
            results = _search_raw(f"{term} manufacturer {place}".strip())
        except ExaUnavailable as e:
            log_event(run_id, "discovery", f"search unavailable: {e}")
            return
        except Exception as e:
            log_event(run_id, "discovery", f"search failed: {e}")
            continue
        for r in results:
            if len(run_supplier_ids(run_id)) >= settings.max_suppliers_per_run:
                return
            _analyze(run_id, r["url"])


def run_discovery(run_id: int, order: OrderRequest) -> None:
    if order.location_mode != "strict":
        # Explicitly broader runs must actually query the broader area, not just
        # relax filtering on results from the same city queries.
        fallback_discovery(run_id, order)
    marketplace_order = order if order.location_mode == "strict" else order.model_copy(update={"city": None, "state": None})
    named = marketplace_leads(marketplace_order) if settings.marketplace_leads else []
    save_meta(run_id, marketplace_leads=named)
    if named:
        platforms = sorted({s["platform"] for lead in named for s in lead.get("sources", [])})
        log_event(run_id, "discovery", f"{len(named)} seller lead(s) from {', '.join(platforms)} indexed listings "
                                       "(listing mentions are unverified; supplier websites provide evidence)")
    for url in _lead_urls(order, named):
        if len(run_supplier_ids(run_id)) >= settings.max_suppliers_per_run:
            break
        _analyze(run_id, url)

    if settings.use_agents and len(run_supplier_ids(run_id)) < settings.max_suppliers_per_run:
        try:
            agent = create_agent(get_llm(), build_tools(run_id), system_prompt=PROMPT)
            agent.invoke(
                {"messages": [("user", order_brief(order))]},
                config={"recursion_limit": settings.agent_recursion_limit},
            )
        except Exception as e:
            log_event(run_id, "discovery", f"agent stopped: {e}")

    if not run_supplier_ids(run_id):
        log_event(run_id, "discovery", "agent found nothing; running plain search fallback")
        fallback_discovery(run_id, order)
    log_event(run_id, "discovery", f"{len(run_supplier_ids(run_id))} supplier(s) saved")
