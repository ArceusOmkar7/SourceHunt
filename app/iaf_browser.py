"""Local IAF website worker. One thread owns one browser and serializes all lookups.

No private endpoints, password storage, CAPTCHA solving, or allowance bypass. Login
is interactive in an isolated browser profile. The server must run on localhost.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .config import settings
from .db import connect, now
from .text import norm_name, norm_number

BASE = "https://www.iafcertsearch.org"
METHOD = "iaf_browser"


def company_key(name: str) -> str:
    return norm_name(re.sub(r"^\s*m\s*/\s*s\s+", "", name, flags=re.I))


def matches_company(expected: str, actual: str) -> bool:
    return bool(company_key(expected)) and company_key(expected) == company_key(actual)


def matches_location(supplier: dict, address: str) -> bool:
    city = norm_name(supplier.get("city"))
    # Never verify on a company-name match alone, or on a guessed city.
    if not city or not re.search(r"\b" + re.escape(city) + r"\b", norm_name(address)):
        return False
    state = norm_name(supplier.get("state"))
    return (not state or bool(re.search(r"\b" + re.escape(state) + r"\b", norm_name(address))))


def parse_certificate(text: str, url: str, supplier: dict) -> dict | None:
    """Parse visible certificate-page text; missing/ambiguous evidence is not verified."""
    if not re.fullmatch(re.escape(BASE) + r"/certification/[A-Za-z0-9]+", url):
        return None
    body = text.partition("CONFIRMATION OF CERTIFICATE")[2]
    intro = body.partition("hereby certifies that")[2].partition("has been assessed")[0]
    lines = [x.strip() for x in intro.splitlines() if x.strip()]
    if len(lines) < 2 or not matches_company(supplier["name"], lines[0]):
        return None
    address = " ".join(lines[1:])
    if not matches_location(supplier, address):
        return None

    def value(label: str) -> str:
        match = re.search(r"(?:^|\n)" + re.escape(label) + r"\s*\n([^\n]+)", body)
        return match[1].strip() if match else ""

    standard, number, status = value("Standard"), value("Certificate Number"), value("Status")
    issuer_match = re.search(r"The Certification Body of\s+([^\n]+)", body)
    if (not re.fullmatch(r"ISO\s+\d+(?:-\d+)?:\d{4}", standard)
            or not number or "*" in number or status.lower() != "active" or not issuer_match):
        return None
    expiry = value("Expiry Date") or value("Expiration Date") or value("Valid Until")
    # Unknown expiry formats are preserved as text, never guessed.
    if expiry:
        parsed = None
        for fmt in ("%B %d, %Y", "%d %B %Y", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(expiry, fmt).date()
                break
            except ValueError:
                pass
        if parsed and parsed < datetime.now(timezone.utc).date():
            return None
    scope = body.partition("Scope of Registration\n")[2].partition("\nSites (")[0].strip()
    return {"company": lines[0], "address": address, "standard": standard, "number": number,
            "issuer": issuer_match[1].strip(), "status": "Active", "expiry": expiry or None,
            "scope": scope or None, "last_updated": value("Last Updated At") or None,
            "source_url": url}


class Paused(Exception):
    def __init__(self, status: str, detail: str):
        self.status, self.detail = status, detail
        super().__init__(detail)


class BrowserWorker:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="iaf-browser")
        self.context = self.page = self.runtime = None
        self.state = {"status": "disconnected", "detail": "Connect IAF and sign in before searching."}

    def status(self) -> dict:
        return {"enabled": settings.iaf_browser_enabled, **self.state}

    def _set(self, status: str, detail: str) -> dict:
        self.state = {"status": status, "detail": detail, "checked_at": now()}
        return self.status()

    def _open(self, interactive: bool = False):
        from playwright.sync_api import sync_playwright
        if self.page and self.page.is_closed():
            try:
                self.context.close()
            except Exception:
                pass
            self.context = self.page = None
        if interactive and self.context:
            self.context.close()
            self.context = self.page = None
        if not self.context:
            if not self.runtime:
                self.runtime = sync_playwright().start()
            self.context = self.runtime.chromium.launch_persistent_context(
                str(settings.iaf_browser_profile), headless=not interactive,
                accept_downloads=False, viewport={"width": 1280, "height": 900})
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
            self.page.set_default_timeout(15000)

    def _guard(self):
        self.page.locator("body").wait_for()
        text = self.page.locator("body").inner_text()
        if re.search(r"verification limit reached|you have reached.{0,60}limit|insufficient credit|no (?:remaining )?verifications|upgrade.{0,30}to (?:view|verify|continue)", text, re.I):
            raise Paused("access_limited", "IAF access limit reached. Check your account allowance on IAF.")
        if re.search(r"verify you are human|complete the captcha|security verification", text, re.I):
            raise Paused("challenge_required", "Complete the security check in the IAF browser.")
        if re.search(r"/(?:login|forgot|two-factor)", self.page.url) or re.search(r"Email Guard|verification input", text):
            raise Paused("login_required", "Sign in and complete OTP in the IAF browser, then check connection.")
        # This navigation control is present in the authenticated IAF dashboard/profile.
        try:
            self.page.get_by_role("link", name="notifications", exact=True).wait_for(state="visible", timeout=5000)
        except Exception:
            raise Paused("login_required", "IAF login could not be confirmed. Reconnect and sign in.")

    def _goto(self, url: str):
        if not url.startswith(BASE + "/"):
            raise ValueError("Only IAF website pages are allowed")
        response = self.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        if response and response.status in (403, 429):
            raise Paused("access_limited", f"IAF paused access (HTTP {response.status}). No retries were made.")

    def _session(self, interactive: bool) -> dict:
        try:
            self._open(interactive)
            self._goto(BASE + "/advanced-search")
            self._guard()
            return self._set("ready", "Logged into IAF. Supplier searches can check certificates automatically.")
        except Paused as e:
            if interactive and e.status == "login_required":
                try:
                    self._goto(BASE + "/login")
                except Exception:
                    pass
            return self._set(e.status, e.detail)
        except Exception:
            return self._set("error", "Could not open IAF. Check browser installation and connection; reconnect to retry.")

    def session(self, interactive: bool = False) -> dict:
        if not settings.iaf_browser_enabled:
            return self._set("disabled", "IAF browser verification is disabled.")
        return self.pool.submit(self._session, interactive).result(timeout=75)

    def _cache_key(self, supplier: dict) -> str:
        return json.dumps([company_key(supplier["name"]), norm_name(supplier.get("city")),
                           norm_name(supplier.get("state"))])

    def _budget(self, company: str):
        stamp = datetime.now(timezone.utc)
        month = stamp.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
        year = stamp.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
        with connect() as c:
            counts = [c.execute("SELECT COUNT(*) FROM iaf_browser_usage WHERE used_at>=?", (s,)).fetchone()[0]
                      for s in (month, year)]
            if counts[0] >= settings.iaf_browser_monthly_limit or counts[1] >= settings.iaf_browser_yearly_limit:
                raise Paused("budget_exhausted", "Local IAF profile budget reached. Existing cached results remain available.")
            # Reserve before navigation, including failed opens. Never refund to evade limits.
            c.execute("INSERT INTO iaf_browser_usage(company, used_at) VALUES (?, ?)", (company, now()))

    def _lookup(self, supplier: dict) -> dict:
        key = self._cache_key(supplier)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=settings.iaf_browser_cache_days)).isoformat(timespec="seconds")
        with connect() as c:
            row = c.execute("SELECT response FROM iaf_browser_cache WHERE key=? AND fetched_at>=?", (key, cutoff)).fetchone()
        if row:
            return {**json.loads(row[0]), "cached": True}
        if not supplier.get("city"):
            return {"status": "needs_location", "detail": "Supplier city is required to match an IAF record.", "certificates": []}
        if self.state["status"] in ("login_required", "challenge_required", "access_limited", "budget_exhausted", "error"):
            return {**self.state, "certificates": []}
        try:
            self._open()
            self._goto(BASE + "/advanced-search")
            self._guard()  # No supplier search is submitted until login is confirmed.
            for name in ("Start a Quick Search", "Skip the guide", "Accept necessary cookies only"):
                button = self.page.get_by_role("button", name=name, exact=True)
                if button.is_visible():
                    button.click()
            self.page.get_by_role("textbox", name="Search by keyword, company, or certificate", exact=True).fill(supplier["name"])
            self.page.get_by_role("button", name="search Search", exact=True).click()
            self.page.get_by_role("heading", name="Certified Entities", exact=True).wait_for()
            self._guard()
            links = self.page.locator("h3 a[href^='/certified-entity/']")
            # Wait for actual result cards or the site's explicit no-results message.
            self.page.wait_for_function("""() => document.querySelector('h3 a[href^="/certified-entity/"]') || /no (?:results|companies|records) found/i.test(document.body.innerText)""", timeout=15000)
            candidates = [(a.inner_text(), a.get_attribute("href")) for a in links.all()]
            exact = list(dict.fromkeys(href for name, href in candidates if matches_company(supplier["name"], name)))
            if len(exact) != 1:
                return {"status": "ambiguous" if exact else "not_found", "detail": "No unique exact company match in the displayed IAF results.", "certificates": []}
            if not re.fullmatch(r"/certified-entity/[A-Za-z0-9]+", exact[0]):
                raise ValueError("Unexpected IAF company link")
            self._budget(supplier["name"])
            self._goto(BASE + exact[0])
            self._guard()
            self.page.get_by_role("heading", name="Certifications", exact=True).wait_for()
            self.page.get_by_role("link", name="View Certificate", exact=True).first.wait_for(state="visible")
            paths = list(dict.fromkeys(self.page.get_by_role("link", name="View Certificate", exact=True).evaluate_all("els => els.map(a => a.getAttribute('href'))")))
            certs = []
            for path in paths[:6]:
                if not re.fullmatch(r"/certification/[A-Za-z0-9]+", path or ""):
                    continue
                self._goto(BASE + path)
                self._guard()
                self.page.get_by_role("heading", name="CONFIRMATION OF CERTIFICATE", exact=True).wait_for()
                record = parse_certificate(self.page.locator("body").inner_text(), self.page.url, supplier)
                if record:
                    certs.append(record)
            result = {"status": "matched" if certs else "unconfirmed", "certificates": certs,
                      "checked_at": now(), "profile_url": BASE + exact[0], "cached": False,
                      "detail": f"{len(certs)} active certificate(s) matched by company and location on IAF."}
            if certs:
                with connect() as c:
                    c.execute("INSERT OR REPLACE INTO iaf_browser_cache VALUES (?, ?, ?)", (key, json.dumps(result), now()))
            self._set("ready", "IAF login confirmed; last supplier check completed.")
            return result
        except Paused as e:
            self._set(e.status, e.detail)
            return {"status": e.status, "detail": e.detail, "certificates": []}
        except Exception:
            self._set("error", "IAF website lookup did not complete. Reconnect to retry; no certificate was verified.")
            return {"status": "error", "detail": self.state["detail"], "certificates": []}

    def lookup(self, supplier: dict) -> dict:
        if not settings.iaf_browser_enabled:
            return {"status": "disabled", "detail": "IAF browser verification is disabled.", "certificates": []}
        # Serial owner also prevents concurrent searches changing the shared page.
        return self.pool.submit(self._lookup, supplier).result(timeout=300)

    def close(self):
        def cleanup():
            try:
                if self.context:
                    self.context.close()
            finally:
                if self.runtime:
                    self.runtime.stop()
                self.context = self.page = self.runtime = None
                self._set("disconnected", "Connect IAF and sign in before searching.")
        self.pool.submit(cleanup).result(timeout=15)


worker = BrowserWorker()


def apply_result(supplier_id: int, result: dict) -> int:
    """Store checked website evidence with its real provenance, never as an API result."""
    from .store import get_supplier
    sup = get_supplier(supplier_id)
    if not sup or result.get("status") != "matched":
        return 0
    count = 0
    for rec in result.get("certificates", []):
        if not matches_company(sup["name"], rec["company"]) or not matches_location(sup, rec["address"]):
            continue
        if (rec.get("status") != "Active" or not rec.get("number") or "*" in rec["number"]
                or not re.fullmatch(re.escape(BASE) + r"/certification/[A-Za-z0-9]+", rec.get("source_url", ""))):
            continue
        checked = result["checked_at"]
        note = (f"IAF website: Active; checked {checked}. {rec['address']}. "
                f"Last updated: {rec.get('last_updated') or 'not displayed'}. "
                f"Expiry: {rec.get('expiry') or 'not displayed'}. {rec['source_url']}")
        with connect() as c:
            rows = c.execute("SELECT * FROM certifications WHERE supplier_id=?", (supplier_id,)).fetchall()
            same = [r for r in rows if norm_number(r["standard"]) == norm_number(rec["standard"])]
            target = next((r for r in same if norm_number(r["number"]) == norm_number(rec["number"])), None)
            target = target or next((r for r in same if not r["number"] and r["status"] != "verified"), None)
            if target:
                c.execute("UPDATE certifications SET number=?, issuer=?, scope=?, expiry=?, source_url=?, status='verified', method=?, note=?, checked_at=? WHERE id=?",
                          (rec["number"], rec["issuer"], rec.get("scope"), rec.get("expiry"), rec["source_url"], METHOD, note, checked, target["id"]))
            else:
                c.execute("INSERT INTO certifications (supplier_id, standard, number, issuer, scope, expiry, source_url, status, method, note, checked_at, observed_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'verified', ?, ?, ?, ?)",
                          (supplier_id, rec["standard"], rec["number"], rec["issuer"], rec.get("scope"), rec.get("expiry"), rec["source_url"], METHOD, note, checked, checked))
            # A later website extraction can reintroduce the same numberless claim.
            c.execute("DELETE FROM certifications WHERE supplier_id=? AND standard=? AND number='' AND status IN ('claimed','unverifiable')",
                      (supplier_id, rec["standard"]))
        count += 1
    return count
