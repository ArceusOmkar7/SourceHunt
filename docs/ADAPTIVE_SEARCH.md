# Adaptive search recovery

New searches run `discover -> adaptive -> preliminary rank -> certify -> finalize`.
The adaptive stage assesses how many suppliers pass the requested location filter
and earn at least 20/40 for product capability. Matching only a material/process
does not qualify. The default target is three relevant suppliers, capped by the
configured ordinary supplier limit. A sufficient shortlist incurs no recovery
queries or extra model calls.

When the shortlist is weak, the stage reuses parsed product alternatives and,
when agent mode is enabled, asks the configured model for up to three equivalent
catalogue names. Query construction keeps the user's material, process, city and
state; it varies catalogue, factory-address, capability and quality strategies.
Each round reassesses the observed shortlist and stops once the target is met.
Synonyms are carried forward to capability ranking, with the original product,
certification requirements and other constraints preserved.

Recovery defaults to four extra queries and eight extra site-read attempts.
Domains are deduplicated, including initial candidates and failed reads. This
separate allowance allows recovery even when the ordinary candidate cap was
filled by out-of-area suppliers. These extra candidates still pass normal
location filtering, certificate checks and ranking. Search/provider failures
retain the existing shortlist and are recorded in the activity log.

The report is stored in run metadata and returned as `adaptive_search` by the
results API: before/after quality, attempts, queries, strategies, page counts,
outcome and an optional location-expansion offer. The UI summarizes recovery
and shows the pending question after the search finishes.

## Location approval

An exhausted city-restricted search offers **Search across India** or **Keep
current area**. Merely showing the offer never starts a wider search.
`POST /runs/{id}/location-decision` requires an explicit JSON `approved` boolean.
A false decision retains the city scope. True creates a separate run with
`location_mode=rank`, searching across India with the original city as a ranking
preference. All other order constraints are preserved; the original run remains
city-restricted. The child records the parent, approval time and scope.

Approval and child creation are transactional; repeated approval returns the
same child rather than launching duplicates. In-progress runs or runs without
a pending offer cannot be expanded through this route. A declined offer cannot
be silently reversed. Broader queries are issued only for orders whose location
mode already explicitly permits them.

Settings: `ADAPTIVE_SEARCH_ENABLED`, `ADAPTIVE_MIN_SUPPLIERS`,
`ADAPTIVE_MAX_QUERIES`, `ADAPTIVE_MAX_PAGES`. Existing saved searches are not
rerun or geographically expanded by enabling this feature.
