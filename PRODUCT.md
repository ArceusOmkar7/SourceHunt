# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

delegated: plain HTML, CSS and vanilla JavaScript in `ui/`, served by the existing FastAPI app (no build step, no framework). Chosen because the backend already serves the API, the screen count is small, and a static folder is the easiest thing for a student project to run and explain.

## Users

Inferred from the project brief, not yet confirmed: a buyer or procurement engineer in India who needs an industrial product (for example steel rods or forged flanges) made in a specific city and has to decide which manufacturer to contact. They work at a desk, on a laptop, in daylight, and are comfortable with spreadsheets and supplier portals. They are not experts in certification schemes; they need to see what is proven and what is only claimed.

## Product Purpose

The user says what they need and where. The system finds manufacturers in that location, reads the certificates and licences each one claims, checks the claims that can be checked, and recommends which manufacturer to contact first, with the reasons and the caveats. Success is a defensible shortlist with published email and phone links so the buyer can contact the seller directly.

## Positioning

Every fact is tagged by how sure we are (verified, claimed, unknown) and sourced, and capacity, lead time and price are never guessed. A marketplace listing cannot truthfully say that.

## Operating Context

Indian industrial procurement. Certificates in play: ISO management-system certificates (issuer accreditation against the NABCB list, with a free manual IAF website lookup and saved evidence notes when no API is configured), NABL lab accreditation, and BIS licences for products under a Quality Control Order. Optional paid IAF export matching is a separate workflow. BIS has no public lookup, so BIS licences become a manual follow-up. A search takes several minutes because a local language model reads each supplier website.

## Capabilities and Constraints

- Backend API (FastAPI): `POST /chat` (asks one clarifying question if product or city is missing), `GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/results`, `GET /health`, `POST /admin/load/{kind}`.
- Search uses separate required Product and Location inputs. The entered location filters suppliers to that city and recognized nearby industrial areas; other and unconfirmed locations are excluded. No search-area dropdown is shown.
- Results: recommendation, ranked supplier cards, certificates with status and method, and score breakdown. The warning-bullet block remains removed; empty certificate displays read "No Certifications found".
- Selected supplier map: clicking a supplier updates a Google Maps iframe above its details, in a 350px right column above 740px and stacked below the supplier list on smaller screens. Browser embeds request zoom 17 and require no configured Maps API key; the external embed remains a best-effort dependency.
- Location evidence: `GET /suppliers/{id}/location` prefers published business coordinates, then a supplier map embed, then a published plant/street address, then a business-name/location search. Published coordinates/embeds are labeled "Published location"; address/name searches are labeled "Maps search" and do not promise an exact pin. The supplier address and source link are shown when available. No city-center substitute or invented coordinates are used.
- Direct contact: published email and phone links open installed mail/calling apps; missing methods show as unavailable. No RFQ draft or quotation interface.
- No-API IAF workflow: the local browser worker uses a persistent interactive IAF login to check top suppliers automatically, matching company and location before saving active certificate details with source links. Login/OTP and access limits pause checks. Data sources provides Connect IAF and Check connection controls. Manual recorded checks remain available and distinguishable from browser/API results. This is a single-account local prototype; shared/commercial data redistribution requires appropriate authorization.
- Navigation: Discover suppliers, Saved searches, and Data sources; the product name is Supplier Search.
- Reference tables (NABCB, NABL, BIS Quality Control Order) are loaded from CSV; an empty table means "not checked", never "not accredited".
- Undecided: authentication and multi-user history.

## Brand Commitments

The user's words: professional, not fancy. No decorative effects, no novelty layouts.

## Evidence on Hand

No real supplier data is shipped with the UI. Live results come from the API. Any demonstration data must be labelled as synthetic.

## Product Principles

1. Show the evidence, not just the verdict: every certificate carries its status, how it was checked and when.
2. Say what is unknown. Capacity, lead time and price are unknown until the supplier answers.
3. A buyer should be able to scan five suppliers in under a minute and act on the first one.
4. Familiar controls and layout; the tool disappears into the task.

## Accessibility & Inclusion

Target WCAG 2.1 AA (default, not a stated user requirement): full keyboard use, visible focus, status never conveyed by colour alone, readable at 200% zoom, usable on a phone.
