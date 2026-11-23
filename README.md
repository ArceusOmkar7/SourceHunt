# SourceHunt (suppliersearch)

SourceHunt helps you answer one question: *"I need steel rods in Vadodara. Which manufacturer should I contact?"*

You type what you need. Two AI agents find manufacturers in that place. They read each company's website, note the
certificates and licences it claims, and check those claims wherever a public registry allows it. Then the app
recommends the best supplier and tells you why, and what to be careful about.

Every fact gets one of four labels:

- `verified`: checked against an official source
- `claimed`: the company says so, but it is not checked
- `inferred`: worked out from other facts
- `unknown`: we do not know

## What it does (India only)

**Who it is for:** a buyer who needs a manufacturer in an Indian city and wants to know which certificates are real
before asking for a quote.

**Step by step:**

1. **Search.** Type "steel rods in Vadodara". The app finds manufacturers with Exa web search and reads their own
   websites. From IndiaMART it only takes seller names that show up in search results.
2. **Automatic checks.** Each certificate is checked where an Indian or IAF source allows it (see the table below).
   Suppliers are ranked by fixed rules, and the best one is recommended with its warnings.
3. **Contact the seller.** "Email seller" opens your email app with an enquiry you can edit. "Call seller" opens your
   phone app. Both use the contact details on the company's website. If a contact is missing, the button says so and
   links to the website instead. Older searches may need to be run again to pick up emails.
4. **Check IAF by hand (no API needed).** In a supplier's Certificates tab, open "Check on IAF without an API". Copy
   the certificate number, search for it on the IAF website, and save what you found with a short note. A confirmed
   result is marked "Verified by you". The free IAF website only shows part of each profile, and a search suggestion
   alone does not prove a certificate.
5. **Import an IAF export (optional).** If your IAF account has bulk checking and export, download the supplier CSV
   from Data sources, match it on IAF, then import the Companies export back. These are paid IAF features; the free
   account does not have them.
6. **Import your own leads.** Data sources accepts a CSV with `name`, `city`, `state`, `website`, `email` and `phone`.
   The app looks these companies up in future searches. They stay unverified leads.

The app has no quotes, compliance or audit sections. Certificate evidence is kept with each supplier. For every
access option and official source link, see [docs/DATA_ACCESS.md](docs/DATA_ACCESS.md).

**Where each check comes from:**

| Claim | Checked against | Automatic? |
|---|---|---|
| ISO / IATF certificate | IAF CertSearch (bulk match file) | yes, once per trial or paid plan: one upload, one download |
| Who issued an ISO certificate | NABCB list of accredited bodies (nabcb.qci.org.in) | yes |
| NABL lab accreditation | nabl-india.org certificate check and lab search | yes, live |
| BIS licence | licence number format, and whether the product is under a Quality Control Order (bis.gov.in) | partly: there is no public lookup for the licence itself |
| Capacity, lead time, price | the supplier's reply to your quote request | never guessed |

**IAF checks in a local browser:** set `IAF_BROWSER_ENABLED=true`, install Chromium with
`python -m playwright install chromium`, and connect your IAF account from Data sources. New searches then check the
top suppliers using your saved browser login. If IAF asks for a login, an OTP or hits a limit, the checks pause. No
password is saved in the settings. This is a local prototype, not a shared service. Setup, rules and limits are in
[docs/IAF_BROWSER.md](docs/IAF_BROWSER.md). IndiaMART names still come only from search results, not from crawling
IndiaMART.

## How it works

Adaptive search now checks shortlist quality after discovery. Weak results trigger
bounded retries with alternative product terminology and different search
strategies in the requested area. If results remain weak, the UI asks before
starting a separate search across India. See [docs/ADAPTIVE_SEARCH.md](docs/ADAPTIVE_SEARCH.md).

```
request ──► read the order (LLM) ──► QCO check ──► Discovery agent ──► location filter + first rank
                                                   (Exa search,               │
                                                    read sites, extract)      ▼
     results ◄── recommendation ◄── final rank + quote drafts ◄── Certification agent
                  (code picks,                                     (NABCB, NABL, IAF, BIS)
                   LLM explains)
```

| Step | Done by | What happens |
|---|---|---|
| Read the order | LLM (`qwen3.5:4b` via Ollama) | finds the product, other names for it, and the city. If Ollama is down, a simple text pattern is used instead |
| QCO check | code | is the product under a BIS Quality Control Order? (the QCO table must be loaded) |
| Discovery agent | LLM + Exa | searches for suppliers and reads their sites with the tools `search_suppliers`, `analyze_supplier_site` and `list_found_suppliers`. If the agent gets stuck, a plain search is used. Exa is used through its free public MCP server (`https://mcp.exa.ai/mcp`, no key): `web_search_exa` finds sites and `web_fetch_exa` reads a page plus its usual subpages (about, certifications, quality, products, contact) in one call |
| Extraction | 2 LLM calls | first the facts, then the certificates. A number or issuer that is not in the page text is thrown away |
| Location filter | code | `strict` (default): only the city and nearby industrial areas. `rank`: all of India, the city first. `any`: no filter |
| Certification agent | LLM + tools | uses `check_issuer_nabcb`, `verify_iaf`, `check_lab_nabl` and `record_manual_followup`. A guard finishes any check it skipped and blocks calls to the wrong tool |
| Ranking | code | location 20 + capability match 40 + certificates 40. Same input, same order. The LLM never decides the ranking |
| Recommendation | code + LLM | the code picks the winner; the LLM only explains the choice from the saved facts |
| Quote request | template | asks for capacity, lead time, minimum order, price and test certificates, which public data cannot tell you |

### What each source proves

| Source | What it proves | How it is used |
|---|---|---|
| NABCB list | the body that issued the certificate is accredited in India, **for that scheme** (Quality, Environmental, ...) | copied from nabcb.qci.org.in and checked locally. Not being on the list does **not** mean fake: the body may be accredited abroad |
| IAF CertSearch API | the company holds the certificate, and the number matches the record | only for the top `VERIFY_TOP_K` suppliers. Results are cached and the number of calls is capped. Needs your IAF key |
| IAF bulk match (no API) | the same as the API, using IAF's "Import Company Data" and Companies list export | needs IAF's paid business plan. `iaf-export` writes the CSV, you upload it on IAF, and `iaf-import` reads the export back. Steps and email drafts: `docs/IAF_ACCESS_PLAN.md`. Not yet tried with a real IAF file |
| IndiaMART | nothing; it only gives seller names | names from web search results are used as leads, and the company's own website is what gets read. Turn off with `MARKETPLACE_LEADS=false` |
| BIS list | whether the product is under a Quality Control Order, so a BIS licence may be needed | copied from bis.gov.in. Products that were removed from the list are left out |
| NABL | a lab claim is backed by a current NABL accreditation | checked live on nabl-india.org by certificate number (TC-/CC-/MC-) or lab name. One request a second, cached for 30 days, contact details not saved. A number that belongs to another organisation does not count. If the site is down, a loaded CSV is used, and if there is none, a manual follow-up is created. Turn off with `NABL_LIVE=false` |
| BIS licence number | the licence is real | **there is no public API**, so it is saved as a manual follow-up with the licence number |

Capacity, lead time and price are never scored or guessed. They stay `unknown until the supplier replies to an RFQ`.

## Setup

The app uses the shared virtual environment one folder up (`..\.venv`), which already has FastAPI, LangGraph, Ollama
and Exa. In a new environment, run `pip install -r requirements.txt`.

```bash
cd suppliersearch
copy .env.example .env      # Exa needs no key; add the IAF keys when you have them
..\.venv\Scripts\python.exe -m app.cli init
```

Download the model once: `ollama pull qwen3.5:4b`. Keep thinking off (`OLLAMA_REASONING=false`). With it on, one
extraction call took about 500 seconds on a 6 GB GPU instead of about 17 seconds.

### Load the reference data

The NABCB list of accredited certification bodies and the BIS list of products that need compulsory certification
are read from their official pages. Load both with one command, or with the "Update from official sites" button in
the app's left panel:

```bash
..\.venv\Scripts\python.exe -m app.cli refresh          # or: refresh nabcb / refresh bis
```

| Table | Source page | What is loaded |
|---|---|---|
| NABCB bodies | nabcb.qci.org.in/management-system-certification/ (minus nabcb.qci.org.in/suspended-bodies/) | one row per body per scheme, with certificate number and validity. Rows NABCB hides are skipped |
| BIS products | bis.gov.in, Scheme-I "Products under compulsory certification" | the IS number, product and Quality Control Order for each product in force. Removed products are skipped |

Each refresh replaces the whole table, so withdrawn bodies and products disappear. If a page suddenly returns far
fewer rows than expected, the page layout has probably changed, so the refresh stops and keeps the old data. These
pages change slowly; refreshing once a month is enough.

NABL needs nothing loaded: lab claims are checked live on nabl-india.org. If the site is down, the app uses a list you
loaded with `app.cli load nabl file.csv` (see `data/templates/nabl_labs.csv`); otherwise the claim becomes a manual
follow-up. You can also load `nabcb` and `qco` from CSV with `load`.

An empty table means "not checked" and is shown that way. It never means "not accredited".

You can also add discovery leads: unverified company names that the discovery agent will look up and read.

```bash
..\.venv\Scripts\python.exe -m app.cli load leads data\leads.csv
..\.venv\Scripts\python.exe -m app.cli load epc   eepc_catalogue.pdf          # uses the LLM, best effort
..\.venv\Scripts\python.exe -m app.cli load mca   company_master.csv --state Gujarat --city Vadodara --keywords steel,metal
```

## Run it

From the command line:

```bash
..\.venv\Scripts\python.exe -m app.cli run "steel rods in Vadodara"
```

Web app and API (one server):

```bash
..\.venv\Scripts\python.exe -m app.cli serve
```

Open http://127.0.0.1:8000 for the app; the API docs are at http://127.0.0.1:8000/docs. Type what you need, for
example "steel rods in Vadodara". If the product or city is missing, the app asks you one short question.

While it works, you see live progress. When it is done, you get:

- the recommendation and its warnings
- a ranked table of suppliers, where each certificate shows its status and a three-step check (claimed, issuer
  accredited, verified)
- a detail panel for each supplier: its certificates and how each was checked, what it says it makes, and how its
  score was worked out
- a draft quote request you can copy

A search takes several minutes. It keeps running if you close the page; open it again from "Recent searches".

The web app is plain HTML, CSS and JavaScript in `ui/`, with no build step. `PRODUCT.md` describes the product and
`DESIGN.md` the visual design (made with the [Impeccable](https://impeccable.style) design skill in `.claude/skills/`).

| Endpoint | What it does |
|---|---|
| `GET /runs` | recent searches, newest first |
| `POST /chat` `{"message": "steel rods", "history": [], "mode": "strict"}` | asks one question if the product or city is missing, otherwise starts a search |
| `POST /runs` | starts a search directly (`order_text`, optional structured `order`) |
| `GET /runs/{id}` | status and progress of a search |
| `GET /runs/{id}/results` | recommendation, ranked suppliers, certificates with status, quote drafts |
| `GET /suppliers/{id}` | one supplier with all its facts and certificates |
| `POST /suppliers/{id}/certifications` `{"standard", "number", "issuer", "run_id"}` | adds certificate details from the supplier's reply, checks them right away and re-ranks the search |
| `GET /iaf-export`, `GET /runs/{id}/iaf-export` | CSV of all saved suppliers (or one search's) for IAF's Import Company Data |
| `POST /iaf-import?run_id=` | loads the Companies list exported from IAF CertSearch (CSV/JSON/JSONL) |
| `POST /admin/refresh/{nabcb\|bis\|all}` | reloads the NABCB / BIS tables from the official pages |
| `POST /admin/load/{nabcb\|nabl\|qco\|leads}` | uploads a CSV |
| `GET /health` | Ollama, model, Exa/IAF settings, IAF credits left, table sizes |

## What is saved (SQLite, `data/suppliersearch.db`)

Suppliers, facts (each with a label and a source), certificates (status, how it was checked, note, date), searches
and their progress log, the registry tables, a cache of IAF answers with a count of credits used, and a page cache so
the same website is not fetched twice.

## Tests

```bash
..\.venv\Scripts\python.exe -m pytest -q
```

70 tests cover:

- matching company names
- dropping facts that are not in the page text, including the GST/IEC and IS-standard mix-ups seen on real
  supplier sites
- the registries and the Exa output parsing
- the IAF client with fake HTTP responses: caching, credit limits and errors
- ranking and wrong-tool protection
- the full pipeline with fake Exa, LLM and IAF
- the API, and that the web app is served

The web app itself has no automated tests. It was checked by hand in a browser, at desktop and phone sizes, with real
search data.

## Known limits

- **IAF has not been tried live.** No IAF key was available. The client follows IAF's developer guide and was only
  tested with fake responses. We did not know the names of the certificate fields in IAF's answer, so the client
  looks for the claimed certificate number anywhere in it. After your first real call, look at `iaf_cache` in
  `data/suppliersearch.db` and tighten `IAFClient._interpret` if needed. Until then, ISO certificates show
  "IAF not run" and stay `claimed`.
- **The full pipeline has run live** on "steel rods in Vadodara" with the Exa server and `qwen3.5:4b`. It found
  6 real Vadodara manufacturers in about 10 minutes and correctly left out one that was outside the area. That run
  showed two extraction mistakes: GST/IEC numbers listed as certificates, and the IS standard number read as a BIS
  licence number. Both are fixed and covered by tests. A 4B model gives different answers from run to run, which is
  why the guards, text checks and fallbacks exist.
- **The Exa server is free and public**, with no published rate limit. Each call is retried once. It cannot crawl
  subpages, so the app tries common paths (`/about-us`, `/certifications`, `/quality`, `/products`, ...). A site
  that uses other page names will show fewer claims.
- **The app only finds what Exa finds online.** Small companies without a website are missed. Each supplier needs
  about 2 LLM calls (30 to 50 seconds), so a search with 6 suppliers takes several minutes.
- **QCO matching uses keywords** (including the product's other names). Treat a match as "a BIS licence may be
  needed" and confirm it on the BIS site.
- **Marketplaces** (IndiaMART and similar) and Volza are never read directly, because their terms limit automated
  reading.
- **Location** means the city, plus a small built-in list of nearby areas for Vadodara. For other cities, add entries
  in `app/ranking.py` (`NEARBY`, `CITY_ALIASES`) and `app/orders.py` (`CITY_STATE`).
