"""The whole run as a LangGraph: parse -> QCO -> discover -> rank -> certify -> recommend."""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..config import settings
from ..db import connect, log_event
from ..models import OrderRequest
from ..orders import parse_order
from ..qco import find_qco
from ..ranking import rank_run
from ..recommend import build_recommendation
from ..rfq import draft_rfq
from ..runs import get_run, load_meta, save_meta, set_status
from .certification import run_certification
from .discovery import run_discovery
from .adaptive import run_adaptive


class RunState(TypedDict, total=False):
    run_id: int
    order: dict
    required: list
    shortlist: list
    candidates: list


def _order(state: RunState) -> OrderRequest:
    return OrderRequest(**state["order"])


def parse_node(state: RunState) -> dict:
    run_id = state["run_id"]
    meta = load_meta(run_id)
    if meta.get("order"):
        order = OrderRequest(**meta["order"])
    else:
        order = parse_order(get_run(run_id)["order_text"])
        save_meta(run_id, order=order.model_dump())
    log_event(run_id, "parse", f"product={order.product!r}, other names={order.product_terms}, "
                               f"city={order.city}, mode={order.location_mode}")
    return {"order": order.model_dump()}


def qco_node(state: RunState) -> dict:
    run_id, order = state["run_id"], _order(state)
    matches = find_qco(order.search_terms())
    required = list(order.required_certifications)
    if matches and not any(r.lower() in ("bis", "isi") for r in required):
        required.append("BIS")
    save_meta(run_id, qco=matches, required=required)
    log_event(run_id, "qco", f"{len(matches)} possible QCO match(es)" if matches
              else "no QCO match (table empty or product not listed)")
    return {"required": required}


def discover_node(state: RunState) -> dict:
    run_discovery(state["run_id"], _order(state))
    return {}


def adaptive_node(state: RunState) -> dict:
    run_adaptive(state["run_id"], _order(state))
    return {"order": load_meta(state["run_id"]).get("order", state["order"])}


def prelim_rank_node(state: RunState) -> dict:
    ranked = rank_run(state["run_id"], _order(state), state["required"])
    candidates = [r["supplier_id"] for r in ranked if not r["excluded"]]
    shortlist = candidates[: settings.verify_top_k]
    log_event(state["run_id"], "rank", f"{len(candidates)} supplier(s) in area, "
                                       f"{len(ranked) - len(candidates)} excluded by location; "
                                       f"shortlist for IAF: {shortlist}")
    return {"shortlist": shortlist, "candidates": candidates}


def certify_node(state: RunState) -> dict:
    for sid in state.get("candidates", []):
        run_certification(state["run_id"], sid, sid in state.get("shortlist", []))
    return {}


def finalize_node(state: RunState) -> dict:
    run_id, order = state["run_id"], _order(state)
    ranked = rank_run(run_id, order, state["required"])
    with connect() as c:
        for r in [x for x in ranked if not x["excluded"]][:3]:
            c.execute("UPDATE run_suppliers SET rfq=? WHERE run_id=? AND supplier_id=?",
                      (draft_rfq(order, r["supplier"]), run_id, r["supplier_id"]))
    rec = build_recommendation(order, ranked, load_meta(run_id).get("qco", []))
    save_meta(run_id, recommendation=rec)
    log_event(run_id, "recommend", f"best supplier id: {rec['best_supplier_id']} ({rec['source']})")
    return {}


def refinalize(run_id: int) -> None:
    """Re-rank a finished run after a certificate's status changed (for example you confirmed one by hand).

    The explanation is regenerated from a template rather than the language model so it is instant and,
    above all, never repeats a stale statement such as "only claimed".
    """
    meta = load_meta(run_id)
    if not meta.get("order"):
        return
    order = OrderRequest(**meta["order"])
    ranked = rank_run(run_id, order, meta.get("required", []))
    save_meta(run_id, recommendation=build_recommendation(order, ranked, meta.get("qco", []), use_llm=False))


def build_graph():
    g = StateGraph(RunState)
    for name, fn in (("parse", parse_node), ("qco", qco_node), ("discover", discover_node),
                     ("adaptive", adaptive_node),
                     ("prelim_rank", prelim_rank_node), ("certify", certify_node),
                     ("finalize", finalize_node)):
        g.add_node(name, fn)
    g.add_edge(START, "parse")
    for a, b in (("parse", "qco"), ("qco", "discover"), ("discover", "adaptive"), ("adaptive", "prelim_rank"),
                 ("prelim_rank", "certify"), ("certify", "finalize")):
        g.add_edge(a, b)
    g.add_edge("finalize", END)
    return g.compile()


def run_pipeline(run_id: int) -> None:
    set_status(run_id, "running")
    try:
        build_graph().invoke({"run_id": run_id})
        set_status(run_id, "done")
    except Exception as e:
        log_event(run_id, "pipeline", f"failed: {e}")
        set_status(run_id, "failed", str(e))
