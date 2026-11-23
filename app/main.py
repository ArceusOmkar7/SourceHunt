import os
import json
import tempfile
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import leads, qco, registry
from .agents.graph import refinalize, run_pipeline
from .config import ROOT, settings
from .db import connect, init_db, now
from .iaf import IAFClient
from .iaf_bulk import apply_export, export_companies
from .iaf_browser import worker as iaf_browser, apply_result as apply_browser_result
from .llm import llm_status, model_name, use_openai
from .models import OrderRequest, RunRequest
from .orders import clarifying_question, parse_order
from .results import build_results
from .runs import create_run, events, fail_stale_runs, get_run, list_runs
from .sources.refresh import refresh
from .sources.tables import SourceError
from .agents.certification import check_cert
from .store import add_reply_cert, get_cert, get_supplier, set_manual_result
from .supplier_locations import locate_supplier

LOADERS = {"nabcb": registry.load_nabcb, "nabl": registry.load_nabl, "qco": qco.load_qco,
           "leads": leads.load_leads_csv}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    fail_stale_runs()
    yield
    iaf_browser.close()


app = FastAPI(title="Supplier search agent", lifespan=lifespan)


class ChatRequest(BaseModel):
    message: str = Field(min_length=2)
    history: list[str] = Field(default_factory=list, description="Earlier messages of this conversation.")
    mode: Literal["strict", "rank", "any"] = "strict"


@app.get("/health")
def health() -> dict:
    llm = llm_status()
    month_left, year_left = IAFClient().budget_left()
    return {"llm_provider": "openai" if use_openai() else "ollama",
            "ollama_reachable": llm["reachable"], "model": model_name(), "model_installed": llm["installed"],
            "exa_configured": bool(settings.exa_mcp_url), "iaf_configured": IAFClient().configured(),
            "iaf_credits_left": {"month": month_left, "year": year_left}, "tables": registry.stats(),
            "iaf_browser": iaf_browser.status(),
            "meta": registry.get_meta(),
            "sources": {"nabl_live": settings.nabl_live, "marketplace_leads": settings.marketplace_leads,
                        "certipedia": settings.certipedia_enabled,
                        "iaf_trial_url": "https://www.iafcertsearch.org/free-trial"}}


@app.post("/chat")
def chat(req: ChatRequest, background: BackgroundTasks) -> dict:
    """The user says what they want; ask one question if the product or city is missing, else start a run."""
    text = " ".join([*req.history, req.message]).strip()
    order = parse_order(text, req.mode)
    question = clarifying_question(order)
    if question:
        return {"type": "clarify", "question": question}
    run_id = create_run(text, order.model_dump())
    background.add_task(run_pipeline, run_id)
    return {"type": "started", "run_id": run_id, "order": order.model_dump(),
            "status_url": f"/runs/{run_id}", "results_url": f"/runs/{run_id}/results"}


@app.post("/runs")
def start_run(req: RunRequest, background: BackgroundTasks) -> dict:
    run_id = create_run(req.order_text, req.order.model_dump() if req.order else None)
    background.add_task(run_pipeline, run_id)
    return {"run_id": run_id, "status_url": f"/runs/{run_id}", "results_url": f"/runs/{run_id}/results"}


@app.get("/runs")
def recent_runs(limit: int = Query(30, ge=1, le=100)) -> list[dict]:
    return list_runs(limit)


@app.get("/runs/{run_id}")
def run_status(run_id: int) -> dict:
    run = get_run(run_id)
    if not run:
        raise HTTPException(404, "unknown run")
    return {"id": run_id, "status": run["status"], "error": run["error"], "events": events(run_id)}


@app.get("/runs/{run_id}/results")
def run_results(run_id: int) -> dict:
    res = build_results(run_id)
    if not res:
        raise HTTPException(404, "unknown run")
    return res


class LocationDecision(BaseModel):
    approved: bool = Field(description="Explicit user choice: search across India, or keep the current area.")


@app.post("/runs/{run_id}/location-decision")
def location_decision(run_id: int, body: LocationDecision, background: BackgroundTasks) -> dict:
    """Only an explicit approval can launch a new run with broader geography."""
    child_id = None
    with connect() as c:
        # Atomic across processes: repeated clicks cannot create multiple broader searches.
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(404, "unknown run")
        if row["status"] != "done":
            raise HTTPException(409, "Wait for the current search to finish")
        meta = json.loads(row["order_json"] or "{}")
        report = meta.get("adaptive_search") or {}
        offer = report.get("expansion_offer")
        if not offer:
            raise HTTPException(409, "This search has no location-expansion request")
        if offer["status"] == "approved":
            if not body.approved:
                raise HTTPException(409, "A wider search was already approved")
            return {"type": "started", "run_id": offer["run_id"]}
        if offer["status"] == "declined":
            if body.approved:
                raise HTTPException(409, "Start a new search to change this location decision")
            return {"type": "kept_location", "run_id": run_id}
        if offer["status"] != "pending" or offer.get("scope") != "india":
            raise HTTPException(409, "No pending location-expansion request")
        if body.approved:
            order = OrderRequest(**meta["order"])
            if order.location_mode != "strict" or not order.city:
                raise HTTPException(409, "The original search is not restricted to a city")
            order = order.model_copy(update={"location_mode": "rank"})
            child_meta = {"order": order.model_dump(), "location_expansion": {
                "parent_run_id": run_id, "approved_at": now(), "scope": "india"}}
            child_id = c.execute("INSERT INTO runs (order_text, order_json, status, created_at) VALUES (?, ?, 'queued', ?)",
                (f"{order.product} across India (preferred city: {order.city})", json.dumps(child_meta), now())).lastrowid
            offer.update(status="approved", run_id=child_id, decided_at=now())
        else:
            offer.update(status="declined", decided_at=now())
        c.execute("UPDATE runs SET order_json=? WHERE id=?", (json.dumps(meta), run_id))
    if child_id:
        background.add_task(run_pipeline, child_id)
        return {"type": "started", "run_id": child_id}
    return {"type": "kept_location", "run_id": run_id}


@app.get("/suppliers/{supplier_id}")
def supplier(supplier_id: int) -> dict:
    sup = get_supplier(supplier_id)
    if not sup:
        raise HTTPException(404, "unknown supplier")
    return sup


@app.get("/suppliers/{supplier_id}/location")
def supplier_location(supplier_id: int) -> dict:
    sup = get_supplier(supplier_id)
    if not sup:
        raise HTTPException(404, "unknown supplier")
    return locate_supplier(sup)


def require_local_browser(request: Request) -> None:
    """The browser holds one person's session, so it is never a public/shared API."""
    local = {"127.0.0.1", "::1", "localhost"}
    if not request.client or request.client.host not in local or request.url.hostname not in local:
        raise HTTPException(403, "IAF browser controls are available only on localhost")
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Cross-origin browser controls are not allowed")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site browser controls are not allowed")
    if not settings.iaf_browser_enabled:
        raise HTTPException(409, "Enable IAF_BROWSER_ENABLED in your local configuration first")


@app.get("/iaf-browser/status")
def iaf_browser_status() -> dict:
    return iaf_browser.status()


@app.post("/iaf-browser/connect")
def iaf_browser_connect(request: Request) -> dict:
    require_local_browser(request)
    return iaf_browser.session(interactive=True)


@app.post("/iaf-browser/check-session")
def iaf_browser_check(request: Request) -> dict:
    require_local_browser(request)
    return iaf_browser.session()


@app.post("/runs/{run_id}/iaf-browser-check")
def iaf_browser_run(run_id: int, request: Request) -> dict:
    require_local_browser(request)
    res = build_results(run_id)
    if not res:
        raise HTTPException(404, "unknown run")
    if res["run"]["status"] != "done":
        raise HTTPException(409, "Wait for this supplier search to finish first")

    from .db import log_event
    checks = []
    for sup in res["suppliers"][:settings.verify_top_k]:
        result = iaf_browser.lookup(sup)
        apply_browser_result(sup["supplier_id"], result)
        checks.append({"supplier": sup["name"], **result})
        log_event(run_id, "certification", f"IAF website: {sup['name']}: {result['status']}. {result['detail']}")
        if result["status"] in ("login_required", "challenge_required", "access_limited", "budget_exhausted", "error"):
            break
    refinalize(run_id)
    return {"results": build_results(run_id), "checks": checks}


class ReplyCert(BaseModel):
    standard: str = Field(min_length=2, max_length=80, description="e.g. ISO 9001:2015, BIS licence, NABL")
    number: str = Field(default="", max_length=60)
    issuer: str = Field(default="", max_length=120)
    expiry: str = Field(default="", max_length=30)
    run_id: int | None = Field(default=None, description="Re-rank this run afterwards.")


@app.post("/suppliers/{supplier_id}/certifications")
def add_certificate(supplier_id: int, body: ReplyCert) -> dict:
    """Certificate details the supplier sent back (number, issuer): saved and checked automatically."""
    cert_id = add_reply_cert(supplier_id, body.standard, body.number, body.issuer.strip() or None,
                             body.expiry.strip() or None)
    if cert_id is None:
        raise HTTPException(404, "unknown supplier")
    check_cert(cert_id, iaf_enabled=True)
    if body.run_id and get_run(body.run_id):
        refinalize(body.run_id)
    return {"certification": get_cert(cert_id)}


class ManualCheck(BaseModel):
    result: Literal["confirmed", "not_found", "mismatch", "reset"]
    note: str = Field(default="", max_length=300)
    run_id: int | None = Field(default=None, description="Re-rank this run afterwards.")


@app.post("/certifications/{cert_id}/manual-check")
def manual_check(cert_id: int, body: ManualCheck) -> dict:
    """Record what you found checking a certificate on the authority's own website (IAF, BIS, NABL...)."""
    cert = set_manual_result(cert_id, body.result, body.note)
    if not cert:
        raise HTTPException(404, "unknown certificate")
    if body.run_id and get_run(body.run_id):
        refinalize(body.run_id)
    return {"certification": cert}


@app.get("/iaf-export")
def iaf_export_all() -> Response:
    """Every saved supplier as a CSV for IAF CertSearch's "Import Company Data" (use it during a trial)."""
    return Response(export_companies(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="iaf-companies-all.csv"'})


@app.get("/runs/{run_id}/iaf-export")
def iaf_export(run_id: int) -> Response:
    """The run's suppliers as a CSV for IAF CertSearch's "Import Company Data" (bulk match)."""
    if not get_run(run_id):
        raise HTTPException(404, "unknown run")
    return Response(export_companies(run_id), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="iaf-companies-run{run_id}.csv"'})


@app.post("/iaf-import")
async def iaf_import(file: UploadFile = File(...), run_id: int | None = Query(None)) -> dict:
    """Read a Companies list exported from IAF CertSearch and record what it proves."""
    data = await file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "file is larger than 5 MB")
    try:
        summary = apply_export(data.decode("utf-8-sig", errors="replace"))
    except ValueError as e:
        raise HTTPException(400, f"could not read the file: {e}")
    if run_id and get_run(run_id):
        refinalize(run_id)
    return summary


@app.post("/admin/refresh/{kind}")
def refresh_reference(kind: str) -> dict:
    """Re-read a reference table from its official page (nabcb, bis, or all)."""
    try:
        refreshed = refresh(kind)
    except SourceError as e:
        raise HTTPException(502, str(e))
    return {"refreshed": [r for r in refreshed if "error" not in r],
            "errors": [{"kind": r["kind"], "message": r["error"]} for r in refreshed if "error" in r],
            "tables": registry.stats(), "meta": registry.get_meta()}


@app.post("/admin/load/{kind}")
async def load_table(kind: str, file: UploadFile = File(...)) -> dict:
    if kind not in LOADERS:
        raise HTTPException(404, f"kind must be one of {sorted(LOADERS)}")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
        tmp.write(await file.read())
    try:
        rows = LOADERS[kind](tmp.name)
    finally:
        os.unlink(tmp.name)
    return {"kind": kind, "rows_loaded": rows, "tables": registry.stats()}


class RevalidatingStatic(StaticFiles):
    """Serve the UI with `no-cache`: the browser must revalidate (cheap 304) so edits show up at once."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


# Mounted last so it never shadows the API routes above.
UI_DIR = ROOT / "ui"
if UI_DIR.is_dir():
    app.mount("/", RevalidatingStatic(directory=UI_DIR, html=True), name="ui")
