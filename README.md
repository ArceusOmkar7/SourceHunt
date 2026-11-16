# suppliersearch

An agentic backend that answers: *"I need steel rods in Vadodara. Which manufacturer should I contact?"*

The user says what they want. Two LangGraph agents find manufacturers in that location, read
what certificates and licences each one claims, check those claims against the registries
that can be checked, and the system recommends the best supplier with the reasons and the
caveats. Every fact is tagged with how sure we are: `verified`, `claimed`, `inferred` or `unknown`.

## The product in one page (India only)

**Who it is for:** a buyer who needs a manufacturer in a given Indian city and wants to know which certificates are
real before sending a quotation request.

**The workflow, start to finish:**

1. **Search.** Type "steel rods in Vadodara". Manufacturers are found by web search (Exa) and read from their own
   websites; IndiaMART search results contribute seller names only.
2. **Automatic checks.** Every certificate claim is checked where an Indian or IAF source allows it (table below),
   suppliers are ranked by fixed rules, and the best one is recommended with its caveats.
3. **Contact the seller.** Email seller opens your email app with an editable enquiry; Call seller opens
   your calling app. Buttons use business details published on the company website. Missing contacts are
   shown as unavailable, with a link to the seller's website. Existing searches may need to be rerun to
   discover emails that were not stored before this update.
4. **Check IAF without an API.** In a supplier's Certificates tab, expand "Check on IAF without an API".
   Copy its certificate number, search on IAF's website, and record the result with an evidence note.
   A confirmed result is labelled "Verified by you". The free website plan has limited profile access;
   search suggestions alone do not verify a certificate.
5. **Optional IAF export import.** If your IAF account has bulk verification and export access, download
   the supplier CSV from Data sources, match it in IAF and import the Companies export. Bulk matching
   and exports are paid features; the free account does not include them.
6. **Import supplier leads.** Data sources accepts a CSV with `name`, `city`, `state`, `website`, `email`
   and `phone`; imported companies seed future website discovery and remain unverified leads.

The interface has no RFQ/quotes, compliance, or audit sections. Certificate evidence stays with each
supplier. Detailed access options and official source links: [docs/DATA_ACCESS.md](docs/DATA_ACCESS.md).

**Where each check comes from:**

| Claim | Checked against | Automatic? |
|---|---|---|
| ISO / IATF certificate | IAF CertSearch (bulk match file) | yes, once per trial or paid plan: one upload, one download |
| Who issued an ISO certificate | NABCB list of accredited bodies (nabcb.qci.org.in) | yes |
| NABL lab accreditation | nabl-india.org certificate check and lab search | yes, live |
| BIS licence | licence-number format; product under a Quality Control Order (bis.gov.in) | partly: the licence itself has no public lookup |
| Capacity, lead time, price | the supplier's RFQ reply | never guessed |

**Local IAF browser checks:** enable `IAF_BROWSER_ENABLED=true`, install Chromium
with `python -m playwright install chromium`, and connect your IAF account from
Data sources. New searches check the top suppliers using a persistent local
browser login. Login/OTP and access limits pause checks; no password is saved in
configuration. This is a local prototype, not a shared-account data service.
See [docs/IAF_BROWSER.md](docs/IAF_BROWSER.md) for setup, evidence rules and limits.
IndiaMART discovery still uses indexed leads rather than a direct crawler.

## How it works

```
request ──► parse order (LLM) ──► QCO check ──► Discovery agent ──► location filter + first rank
                                                 (Exa search,                │
                                                  read sites, extract)       ▼
     results ◄── recommendation ◄── final rank + RFQ drafts ◄── Certification agent
                  (code picks,                                    (NABCB, NABL, IAF, BIS)
                   LLM explains)
```

| Step | Who does it | Notes |
|---|---|---|
| Parse order | LLM (`qwen3.5:4b` via Ollama) | product, alternative names, city. Falls back to a regex if Ollama is down |
| QCO check | code | is the product listed under a BIS Quality Control Order? (needs the QCO table loaded) |
| Discovery agent | LLM + Exa MCP | tools: `search_suppliers`, `analyze_supplier_site`, `list_found_suppliers`. Plain-search fallback if the agent stalls. Exa is reached through its public MCP server (`https://mcp.exa.ai/mcp`, no API key): `web_search_exa` to find sites, `web_fetch_exa` to read a page plus common subpages (about, certifications, quality, products, contact) in one batched call |
| Extraction | 2 LLM calls | facts, then certificates. Numbers and issuers must appear in the page text or they are dropped |
| Location filter | code | `strict` (default): only the city and its nearby industrial areas; `rank`: all India, city first; `any` |
| Certification agent | LLM + tools | `check_issuer_nabcb`, `verify_iaf`, `check_lab_nabl`, `record_manual_followup`. A guard finishes anything it skipped and refuses wrong-tool calls |
| Ranking | code | location 20 + capability match 40 + certificates 40. Repeatable; the LLM never decides the order |
| Recommendation | code + LLM | code picks the winner, the LLM only explains it from the stored facts |
| RFQ | template | capacity, lead time, MOQ, price and test certificates, the facts public data cannot give |

### What each registry proves

| Source | What it proves | How it is used |
|---|---|---|
| NABCB list | the issuing body is accredited in India, **for that scheme** (Quality, Environmental, ...) | refreshed from nabcb.qci.org.in; local check. Not in the list does **not** mean fake (foreign accreditation exists) |
| IAF CertSearch API | the company holds the certificate and the claimed number is in the record | only for the top `VERIFY_TOP_K` suppliers; cached; credit-capped; needs your IAF key |
| IAF bulk match (no API) | same as the API, through IAF's own "Import Company Data" and Companies-list export | needs IAF's paid business plan (the free account has no bulk match or export). `iaf-export` writes the CSV, you upload it in your IAF account, `iaf-import` reads the export back. Steps and email drafts: `docs/IAF_ACCESS_PLAN.md`. Not yet run against a real IAF file |
| IndiaMART | nothing: seller names only | storefront names that appear in web-search results are used as leads; the company's own website is what gets read. Turn off with `MARKETPLACE_LEADS=false` |
| BIS list | whether the product is under a Quality Control Order, so a BIS licence may be required | refreshed from bis.gov.in; de-notified products are left out |
| NABL | a lab claim is backed by a current NABL accreditation | checked live on nabl-india.org's public certificate check (TC-/CC-/MC- numbers) and lab search (by name); one request a second, cached 30 days, contact details not stored. A number that belongs to another organisation is not counted. Falls back to a loaded CSV, then a manual follow-up, if the site is down. Turn off with `NABL_LIVE=false` |
| BIS licence number | licence is genuine | **no public API**: recorded as a manual follow-up with the licence number |

Capacity, lead time and price are never scored or guessed. They are `unknown until the supplier replies to an RFQ`.

## Setup

Uses the shared virtualenv one level up (`..\.venv`), which already has FastAPI, LangGraph, Ollama and Exa.
For a fresh environment: `pip install -r requirements.txt`.

```bash
cd suppliersearch
copy .env.example .env      # Exa needs no key (public MCP server); add the IAF keys when you have them
..\.venv\Scripts\python.exe -m app.cli init
```

Pull the model once if you have not: `ollama pull qwen3.5:4b`. Keep thinking off (`OLLAMA_REASONING=false`):
with it on, one extraction call took ~500 s on a 6 GB GPU instead of ~17 s.

### Load the reference data

The NABCB list of accredited certification bodies and BIS's list of products under compulsory certification are
read from their official pages. One command (or the "Update from official sites" button in the app's left panel):

```bash
..\.venv\Scripts\python.exe -m app.cli refresh          # or: refresh nabcb / refresh bis
```

| Table | Source page | What is loaded |
|---|---|---|
| NABCB bodies | nabcb.qci.org.in/management-system-certification/ (minus nabcb.qci.org.in/suspended-bodies/) | one row per body per scheme, with certificate number and validity; rows NABCB hides are skipped |
| BIS products | bis.gov.in, Scheme-I "Products under compulsory certification" | IS number, product and Quality Control Order for each product in force; de-notified rows are skipped |

Each refresh replaces the whole table (so withdrawn bodies and products disappear) and refuses to write if the page
suddenly gives far fewer rows than expected, because that means the page layout changed; the old data is kept. These
pages change slowly: refresh monthly.

NABL needs nothing loaded: lab claims are checked live on nabl-india.org (by certificate number, or by lab name when
no number is published). If the site is down, a list you loaded with `app.cli load nabl file.csv`
(`data/templates/nabl_labs.csv`) is used, and otherwise the claim becomes a manual follow-up. `load nabcb` and
`load qco` from CSV are also supported.

An empty table means "not checked" and is reported as such. It is never treated as "not accredited".

Optional discovery leads (unverified names that the discovery agent will look up and read):

```bash
..\.venv\Scripts\python.exe -m app.cli load leads data\leads.csv
..\.venv\Scripts\python.exe -m app.cli load epc   eepc_catalogue.pdf          # LLM-assisted, best effort
..\.venv\Scripts\python.exe -m app.cli load mca   company_master.csv --state Gujarat --city Vadodara --keywords steel,metal
```

## Run it

Command line:

```bash
..\.venv\Scripts\python.exe -m app.cli run "steel rods in Vadodara"
```

Web UI and API (one server):

```bash
..\.venv\Scripts\python.exe -m app.cli serve
```

Open http://127.0.0.1:8000 for the UI (API docs at http://127.0.0.1:8000/docs). Type what you need ("steel rods in
Vadodara"); if the product or city is missing it asks one short question. The screen shows live progress, then the
recommendation with its caveats, a ranked supplier table where every certificate carries a status label and a
three-step verification indicator (claimed, issuer accredited, verified), a per-supplier detail panel (certificates and
how each was checked, what the supplier says it makes, how the score was calculated) and a copyable draft quotation
request. A search takes several minutes and keeps running if you close the page; reopen it from "Recent searches".

The UI is plain HTML, CSS and JavaScript in `ui/` (no build step). Product context is in `PRODUCT.md` and the visual
system in `DESIGN.md` (made with the [Impeccable](https://impeccable.style) design skill installed in `.claude/skills/`).

| Endpoint | Purpose |
|---|---|
| `GET /runs` | recent searches (newest first) |
| `POST /chat` `{"message": "steel rods", "history": [], "mode": "strict"}` | asks one question if product or city is missing, otherwise starts a run |
| `POST /runs` | start a run directly (`order_text`, optional structured `order`) |
| `GET /runs/{id}` | status and progress events |
| `GET /runs/{id}/results` | recommendation, ranked suppliers, certificates with status, RFQ drafts |
| `GET /suppliers/{id}` | one supplier with all facts and certificates |
| `POST /suppliers/{id}/certifications` `{"standard", "number", "issuer", "run_id"}` | certificate details from the supplier's reply; checked at once, run re-ranked |
| `GET /iaf-export`, `GET /runs/{id}/iaf-export` | CSV of all saved suppliers (or one run's) for IAF's Import Company Data |
| `POST /iaf-import?run_id=` | load the Companies list exported from IAF CertSearch (CSV/JSON/JSONL) |
| `POST /admin/refresh/{nabcb\|bis\|all}` | re-read the NABCB / BIS tables from the official pages |
| `POST /admin/load/{nabcb\|nabl\|qco\|leads}` | upload a CSV |
| `GET /health` | Ollama, model, Exa/IAF configuration, IAF credits left, table sizes |

## Data stored (SQLite, `data/suppliersearch.db`)

Suppliers, facts (each tagged and sourced), certificates (status, method, note, date), runs and their
event log, the registry tables, an IAF response cache with a credit ledger, and a page cache so the same
site is not paid for twice.

## Tests

```bash
..\.venv\Scripts\python.exe -m pytest -q
```

70 tests cover name matching, grounding (including the GST/IEC and IS-standard slips found on real supplier sites),
registries, the Exa MCP output parsing, the IAF client (mocked HTTP: caching, credit budget, errors), ranking,
wrong-tool protection, the full pipeline with fakes for Exa/LLM/IAF, the API and the UI being served. The UI itself has
no automated tests; it was checked by hand in a browser at desktop and phone widths against real run data.

## Honest limits

- **IAF has not been run live.** No IAF key was available. The client follows the endpoint and header in IAF's
  developer guide and is tested with mocked HTTP only; the response's certificate field names were not available,
  so it searches the response for the claimed certificate number instead of parsing fields. Check
  `data/suppliersearch.db` (`iaf_cache`) after your first real call and tighten `IAFClient._interpret` if needed.
  Until then, ISO certificates show "IAF not run" and stay claimed.
- **The full pipeline has run live** on "steel rods in Vadodara" with the Exa MCP server and `qwen3.5:4b`:
  6 real Vadodara manufacturers in about 10 minutes, one correctly excluded as outside the area. That run exposed
  two extraction mistakes (GST/IEC listed as certificates; the IS standard number read as a BIS licence number),
  which are fixed and covered by tests. A 4B model is inconsistent between runs, which is why the guards,
  grounding checks and fallbacks exist.
- **The Exa MCP server is a free public endpoint** with no documented rate limit. Calls are retried once. It has no
  subpage crawler, so certificate pages are found by trying common paths (`/about-us`, `/certifications`,
  `/quality`, `/products`...); a site that names them differently will show fewer claims.
- **Coverage = what Exa finds online.** Small units without a website are missed. Extraction costs about 2 LLM
  calls (~30-50 s) per supplier, so a run with 6 suppliers takes several minutes.
- **QCO matching is by keywords** (it uses the alternative product names), so treat a match as "a BIS licence may be
  required" and confirm on the BIS site.
- **Marketplaces** (IndiaMART and similar) and Volza are deliberately never fetched; their terms restrict automated reading.
- **Location** is the city (plus a small built-in list of nearby areas for Vadodara). Add more in `app/ranking.py`
  (`NEARBY`, `CITY_ALIASES`) and `app/orders.py` (`CITY_STATE`) for other cities.
