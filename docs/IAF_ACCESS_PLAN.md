# Getting IAF CertSearch data into the app

The IAF API needs an Enterprise plan. These are the routes that stay inside IAF's terms, in the order to try them.
Each step says who does it.

## What the plans allow (checked on iafcertsearch.org/plans, 3 Nov 2026)

| | Free account | Paid business plan (quoted by Sales) |
|---|---|---|
| Searching | unlimited | unlimited |
| Company profiles opened (certificates, scope, status) | 30 a year, 10 a month | matched to your supplier base |
| Bulk verification / bulk company matching | no | yes |
| Data export (CSV, JSON, JSONL, XML) | no | yes |
| API | no | custom enterprise integration |

So on the free account the only way in is opening up to 30 profiles a year by hand. Everything automatic
(bulk match, export, API) needs the paid plan.

There is also a **self-service 7-day free trial** at iafcertsearch.org/free-trial (checked 3 Nov 2026) with
unlimited company matches and bulk verification. That is the way in today.

Not possible: reading IAF pages automatically. A company's public profile page
(iafcertsearch.org/certified-entity/...) shows a CAPTCHA first, so the app cannot open it, even when the
supplier sends the link. A person opens such links.

## Route A: bulk match during the 7-day trial (or a paid plan)

IAF's "Import Company Data" matches a list of companies against its database.

0. **Before starting the trial:** run every search you care about (different products and cities) so the
   database holds as many suppliers as possible. The trial lasts 7 days; use it for one big batch.
1. **You:** sign up at iafcertsearch.org/free-trial (or use a paid plan / academic arrangement).
2. **App:** export every saved supplier at once: `GET /iaf-export`, or
   `python -m app.cli iaf-export --out iaf.csv` (give a run id to export only that run).
3. **You:** download IAF's Excel template from Import Company Data, paste the Company Name and Country columns
   from `iaf.csv`, and put the Reference column (the supplier id) in the identifier field if the template has one.
   Upload it and start the import.
4. **You:** when matching finishes, open the Companies list and export it (CSV is the default).
5. **App:** read it back:
   - browser or API: `POST /iaf-import?run_id=<id>` with the file, or
   - terminal: `python -m app.cli iaf-import export.csv --run <run_id>`

What the app does with the file:
- A certificate number that matches a claim is marked verified (method "IAF CertSearch (bulk match)").
- A claim without a number picks up the number, issuer and expiry from IAF and is marked verified.
- A certificate IAF lists that the supplier never mentioned is added as verified.
- Suspended, withdrawn or expired certificates are marked as a mismatch.
- A company match with no certificate number, or only a loose match, adds a note and proves nothing.

The export's column names are not documented. The reader matches headers loosely; if your first file is not
read, send me its header row and I will add the names.

## Route B: ask IAF for access (send in parallel)

Send the first email below to support@iafcertsearch.org.

## Route C: UKAS CertCheck

Send the second email below to UKAS.

## Not done, on purpose

Calling the IAF website's own search request from code is not built. It is the same lookup the Enterprise API
sells, IAF says it guards against data mining, and the account could be closed.

---

## Email to IAF CertSearch

Subject: Request for bulk or API access for a supplier-verification project (India)

Hello,

I am building a supplier-verification tool for Indian procurement as a university project. Buyers state a
product and a city; the tool finds manufacturers and checks the ISO management-system certificates they claim.

I would like to check these certificates through IAF CertSearch in a way that is within your terms. Could you tell
me:

1. The price of the paid business plan for a small volume, with bulk company matching and data export.
2. Whether API access, or a reduced-price or free arrangement, is available for academic or non-commercial
   research.
3. The column names of the Import Company Data template and of the Companies list export, so that my tool reads
   them correctly.

My expected volume is a few hundred company lookups a year. I will not store IAF data beyond the certificates of
the companies I look up, and I will not republish it.

Thank you,
[Your name]
[Institution, course, email]
[IAF CertSearch account email]

---

## Email to UKAS

Subject: Programmatic access to CertCheck for a research project

Hello,

I am building a supplier-verification tool for Indian procurement as a university project. Many Indian
manufacturers hold management-system certificates from UKAS-accredited bodies, and CertCheck is the right place to
confirm them.

Does UKAS offer an API, a data feed or an approved way to run a small number of lookups (a few hundred a year) by
company name or certificate number from software? If not, is there a usage policy I should follow for manual
lookups?

Thank you,
[Your name]
[Institution, course, email]
