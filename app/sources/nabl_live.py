"""NABL's own public lookups on nabl-india.org, one lab at a time.

The "Find an NABL accredited lab" page and its "Verify Certificate" button are free, need no login, and
nabl-india.org's robots.txt allows all crawling. This module asks the same two questions a person would
(is this certificate number real? which accredited labs match this name?), at most one request a second,
and caches answers so a lab is not looked up twice in a month. Contact names, phones and emails in NABL's
answers are not stored.
"""
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

from ..config import settings
from ..db import connect, now
from ..registry import is_expired

PAGE = "https://nabl-india.org/lab-accreditation/"
AJAX = "https://nabl-india.org/wp-admin/admin-ajax.php"
UA = "SupplierSearch/1.0 (student project; low-volume certificate checks)"
# NABL certificate numbers: TC (testing), CC (calibration), MC (medical), PC (PT providers), RC (RM producers)
NUMBER = re.compile(r"\b(TC|CC|MC|PC|RC)\s*[-/]?\s*(\d{3,6})\b", re.I)
_NONCE = re.compile(r'"nonce"\s*:\s*"([^"]+)"')
KEEP = ("cab_name", "cab_id", "certificate_number", "certificate_no", "status", "application_status", "validity",
        "field", "discipline", "groupname", "city", "state", "certificate_link", "is_active")
_GOOD = re.compile(r"approved and issued", re.I)

_last_call = 0.0


class NablUnavailable(RuntimeError):
    pass


@dataclass
class NablResult:
    status: str  # found | not_found | error
    detail: str
    record: dict = field(default_factory=dict)
    cached: bool = False


def canonical_number(text: str | None) -> str | None:
    m = NUMBER.search(text or "")
    return f"{m.group(1).upper()}-{m.group(2)}" if m else None


def _slim(rec: dict) -> dict:
    return {k: rec[k] for k in KEEP if rec.get(k) not in (None, "")}


def valid_until(rec: dict) -> str | None:
    parts = str(rec.get("validity") or "").split("-")
    return parts[-1].strip() if len(parts) > 1 else None


def is_current(rec: dict) -> bool:
    """Approved, active and not past its validity end date."""
    status = rec.get("status") or rec.get("application_status") or ""
    if status and not _GOOD.search(status):
        return False
    if str(rec.get("is_active", "1")) == "0":
        return False
    return is_expired(valid_until(rec)) is not True


class NablClient:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport

    def _cache_get(self, key: str) -> dict | None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=settings.nabl_cache_days)).isoformat(timespec="seconds")
        with connect() as c:
            row = c.execute("SELECT response FROM nabl_cache WHERE key=? AND fetched_at>=?", (key, cutoff)).fetchone()
        return json.loads(row["response"]) if row else None

    def _cache_put(self, key: str, value: dict) -> None:
        with connect() as c:
            c.execute("INSERT OR REPLACE INTO nabl_cache (key, response, fetched_at) VALUES (?, ?, ?)",
                      (key, json.dumps(value), now()))

    def _ask(self, data: dict) -> dict:
        global _last_call
        wait = 1.0 - (time.monotonic() - _last_call)
        if wait > 0:
            time.sleep(wait)
        try:
            with httpx.Client(transport=self.transport, timeout=25, headers={"User-Agent": UA},
                              follow_redirects=True) as http:
                m = _NONCE.search(http.get(PAGE).text)
                if not m:
                    raise NablUnavailable("NABL page layout changed (no search token found)")
                resp = http.post(AJAX, data={**data, "nonce": m.group(1)})
        except httpx.HTTPError as e:
            raise NablUnavailable(f"NABL site unreachable: {e}") from e
        finally:
            _last_call = time.monotonic()
        try:
            body = resp.json()
        except ValueError:
            raise NablUnavailable(f"unexpected NABL answer (HTTP {resp.status_code})")
        if not body.get("success"):
            raise NablUnavailable("NABL refused the lookup")
        return body.get("data") or {}

    def verify_number(self, number: str) -> NablResult:
        num = canonical_number(number)
        if not num:
            return NablResult("error", f"'{number}' is not a NABL certificate number")
        key = f"cert:{num}"
        cached = self._cache_get(key)
        if cached is None:
            try:
                data = self._ask({"action": "nabl_verify_certificate", "certificate_number": num})
            except NablUnavailable as e:
                return NablResult("error", str(e))
            cached = {"found": bool(data.get("found")), "record": _slim(data.get("certificate") or {})}
            self._cache_put(key, cached)
            hit = False
        else:
            hit = True
        if not cached["found"]:
            return NablResult("not_found", f"NABL has no accreditation record for {num}", cached=hit)
        return NablResult("found", f"NABL record for {num}", cached["record"], hit)

    def search_name(self, name: str) -> list[dict] | None:
        """Accredited labs whose name matches; None when the site could not be asked."""
        key = f"name:{name.strip().lower()}"
        cached = self._cache_get(key)
        if cached is not None:
            return cached["items"]
        try:
            data = self._ask({"action": "nabl_labs_frontend_search", "page": 1, "per_page": 10, "search": name})
        except NablUnavailable:
            return None
        items = [_slim(i) for i in data.get("items") or []]
        self._cache_put(key, {"items": items})
        return items
