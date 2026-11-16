# Supplier data without enterprise subscriptions

Reviewed 4 November 2026.

## IAF: practical no-API workflow

Update 5 November 2026: the local prototype now also has an opt-in browser worker
that checks logged-in IAF website results automatically for the top suppliers.
See [IAF_BROWSER.md](IAF_BROWSER.md) for setup, session handling, matching rules,
limits and the distinction from shared/commercial redistribution. The manual
workflow below remains available when that worker is disabled or paused.

IAF's free website account is the practical route for a small project. The current
plans page lists 10 company profiles per month, capped at 30 annually, with seven
days of access to unlocked profiles. Search suggestions do not consume verification
credits; opening a company or certificate does. Older FAQ text gives different daily
limits, so use the current plans page and the allowance shown in your account.

1. Discover manufacturers from company websites and indexed marketplace leads.
2. Check only the most relevant suppliers on https://www.iafcertsearch.org.
3. In a supplier's **Certificates** tab, expand **Check on IAF without an API**.
4. Copy the certificate number, or the company name if no number is known.
5. Search IAF in your browser. Match the legal entity, location, standard, certificate
   number, active status and validity. A suggested company name is not verification.
6. Return to the app, select the result and enter the profile URL or an evidence note.
   The stored method is `manual_iso`; the UI says **Verified by you**, includes the
   date and note, and recalculates the current shortlist. The result can be reset.

The manual workflow does not automatically scrape IAF or claim a manual observation is an API
response. It requires no API configuration. The website may require login or a
CAPTCHA. It cannot provide a free full-directory download.

Bulk matching and CSV/JSON exports are paid website features, separate from enterprise
API access. Existing `/iaf-export` and `/iaf-import` support an export you are entitled
to obtain. Do not assume a free account or a seven-day profile-access period includes
bulk matching or export. The UI labels this import optional.

For more free checks, use the certificate issuer's own public directory. TÜV Rheinland
Certipedia is already integrated, throttled and cached; it covers that issuer's
certificates, not the full IAF database. NABCB only establishes issuer accreditation,
not that a particular supplier's certificate is valid. An educational access request
to IAF is another possibility, but no academic entitlement has been verified.

Sources:
- https://www.iafcertsearch.org/plans
- https://support.iafcertsearch.org/verifiers/search/search-company-certificates
- https://www.iafcertsearch.org/services/bulk-certificate-verification
- https://support.iafcertsearch.org/iaf-certsearch-faq/iaf-certsearch-faq/general

## IndiaMART

Update 5 November 2026: indexed marketplace discovery now covers IndiaMART,
TradeIndia and ExportersIndia, with bounded queries per product and platform.
Named seller profiles and explicit seller names in TradeIndia product titles
become leads. Category pages and unrelated results are skipped. Sources and
explicit ISO standard mentions are retained in the run results under
`marketplace_leads[].sources`, where mentions are discovery hints rather than
certificate verification. Supplier websites and registry checks provide the
certificate evidence used in ranking. A platform search failure does not stop
the other platforms. No gated phone numbers or platform account data are read.

After a seller's own website establishes the same company identity, explicit
indexed ISO mentions may be saved as numberless `claimed` certificates with method
`marketplace_index`, the listing URL, and an outdated/unconfirmed evidence note.
They go through the normal certificate checks and cannot become verified from
the marketplace mention itself. A result for a different company is not attached.

The app already discovers storefront names from indexed web-search results, then
finds and reads manufacturers' own sites. This supplies candidate companies without
requiring an IndiaMART login. The app does not fetch IndiaMART listing pages or reveal
hidden phone numbers. Indexed names are leads, not certification evidence.

Available routes:

- **Existing indexed discovery:** keep `MARKETPLACE_LEADS=true`. Coverage depends on
  web indexing; product-detail pages without an identifiable storefront are omitted.
- **Supplier-list import:** Data sources → Import supplier leads uploads a CSV to
  `/admin/load/leads`. Columns: `name` (required), `city`, `state`, `website`, `phone`,
  `email`. Use a list you collected or have permission to use. Imported records seed
  discovery; their contact fields are not automatically treated as website evidence.
- **IndiaMART seller CRM integration:** the official Lead Manager Pull API exports a
  seller account's incoming enquiries into CRM. It is not a general supplier directory
  API. It does not solve buyer-side supplier discovery.
- **A direct crawler:** requires confirming the permitted access and fields with
  IndiaMART first. This session could not retrieve the official terms page, so no new
  direct scraping permission was established. No proxy rotation, account cycling,
  hidden-contact extraction or CAPTCHA bypass has been implemented.

Official plugin listing documenting the seller API:
https://marketplace.zoho.com/app/crm/indiamart-official-plugin-for-zoho-crm

## Seller contact actions

Published website emails and phone numbers are extracted and stored; model-suggested
details absent from source text are dropped. Email actions open the user's email app
with a draft. Call actions open the device's calling handler. The application does
not send emails or place calls itself. Missing details produce unavailable buttons
and a seller-website fallback.
