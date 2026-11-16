# Local IAF browser verification

This local prototype searches IAF's rendered website with Playwright. It does not
use the enterprise API or reuse Codex's in-app browser session. Every live search
checks that IAF shows authenticated navigation before entering the supplier name.

## Setup

1. Install requirements and run `python -m playwright install chromium` in the
   project's Python environment.
2. Set `IAF_BROWSER_ENABLED=true` in `.env` and restart the local server. Run one
   Uvicorn worker on `127.0.0.1`, not a public or shared server.
3. Open **Data sources → Connect IAF**. Sign into your account in the separate
   Chromium window and complete OTP/security checks yourself.
4. Return to Data sources and press **Check connection**. The status must say
   **Connected**. The app never accepts or stores an IAF password.
5. Search normally. The top `VERIFY_TOP_K` suppliers are checked automatically,
   including companies with no website certificate claims. For a finished saved
   search, open it, then use **Data sources → Check current suppliers on IAF**.

Chromium's persistent profile in `.local/iaf-browser/` retains login cookies on
this computer. This directory is gitignored and must never be copied into a
deployment, uploaded, or served as static files. Close the browser and remove
that profile locally to clear all saved session data. Normal server shutdown
closes it gracefully. An expired session requires signing in again; the worker
does not promise to keep an account logged in indefinitely.

## Evidence and limits

- One thread owns the browser; simultaneous requests cannot change each other's
  search pages. The worker uses website controls, not undocumented JSON endpoints.
- Company names must match after legal suffix/punctuation normalization. Multiple
  exact matches remain ambiguous; a suggested or fuzzy company name is not proof.
- Each certificate page must match the supplier's stored city and state and show
  an active status, unmasked certificate number, standard, and issuing body. A
  different address in the same city is stored as registry evidence without
  overwriting the supplier's manufacturing address or map.
- Results retain certificate URLs, issuer, scope, displayed expiry (or null), last
  update and check date. They use method `iaf_browser`, distinct from `iaf_api`,
  `iaf_bulk` and user-recorded manual checks. BIS claims are not verified by IAF.
- Only active matching certificates are added. No result, expired, masked,
  mismatched or incomplete records never become verified. A failed search does
  not imply that the supplier has no valid certificates.
- Company+city+state cache lasts seven days by default. Cached evidence is an
  observation at its check date, not a fresh IAF response. At most six certificate
  links on the matched profile are examined per lookup.
- Local profile budgets default to 10/month and 30/year. A profile open is
  reserved before navigation, including failed opens. These counters cannot see
  usage outside this app and do not override the allowance on IAF itself.
- Login/OTP, security challenges, access limits, browser errors and exhausted
  local budgets pause live checks. Reconnect/check connection to retry after
  resolving the cause. No proxy/account rotation, CAPTCHA solving or paid-feature
  bypass is included. The rest of supplier discovery continues.

Local controls: `POST /iaf-browser/connect`, `POST /iaf-browser/check-session`,
`GET /iaf-browser/status`, `POST /runs/{id}/iaf-browser-check`. Mutation controls
reject remote clients, non-local Host headers and cross-origin requests. They
control a single local account, not independent user sessions.

For a shared/commercial product, obtain the appropriate IAF authorization first.
IAF's [terms](https://www.iafcertsearch.org/policies/terms) restrict commercial
redistribution and require membership appropriate to the use case. Website
automation does not grant an unlimited free data feed.
