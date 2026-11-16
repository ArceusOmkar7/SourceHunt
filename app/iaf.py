"""IAF CertSearch API client with caching and a credit budget.

Documented behaviour used here: POST {API_URL}/company with {"company_name": ...}, header
`x-http-authorization: <secret key>`; a credit is charged only for an exact match (94-100),
and 404/401/loose matches are free. The response schema's certificate fields were not
available when this was written, so the response is searched for the claimed certificate
number instead of parsed field by field. Tighten `_interpret` after a first real call.
"""
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

from .config import settings
from .db import connect, now
from .text import norm_name, norm_number


@dataclass
class IAFResult:
    status: str  # verified | company_found | not_found | budget_exhausted | not_configured | error
    detail: str
    numbers_confirmed: list[str] = field(default_factory=list)
    cached: bool = False


class IAFClient:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport

    def configured(self) -> bool:
        return bool(settings.iaf_api_url and settings.iaf_api_key)

    def credits_since(self, since: datetime) -> int:
        with connect() as c:
            row = c.execute(
                "SELECT COALESCE(SUM(credits), 0) AS n FROM iaf_usage WHERE used_at>=?",
                (since.isoformat(timespec="seconds"),),
            ).fetchone()
        return row["n"]

    def budget_left(self) -> tuple[int, int]:
        t = datetime.now(timezone.utc)
        month = self.credits_since(t.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
        year = self.credits_since(t.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0))
        return settings.iaf_credits_per_month - month, settings.iaf_credits_per_year - year

    def _cache_get(self, key: str) -> dict | None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=settings.iaf_cache_days)).isoformat(timespec="seconds")
        with connect() as c:
            row = c.execute("SELECT response FROM iaf_cache WHERE key=? AND fetched_at>=?", (key, cutoff)).fetchone()
        return json.loads(row["response"]) if row else None

    def _cache_put(self, key: str, raw: dict) -> None:
        with connect() as c:
            c.execute("INSERT OR REPLACE INTO iaf_cache (key, response, fetched_at) VALUES (?, ?, ?)",
                      (key, json.dumps(raw), now()))

    def _record_credit(self, company: str) -> None:
        with connect() as c:
            c.execute("INSERT INTO iaf_usage (used_at, company, credits) VALUES (?, ?, 1)", (now(), company))

    def _call(self, company: str) -> dict:
        url = settings.iaf_api_url.rstrip("/") + "/company"
        headers = {"x-http-authorization": settings.iaf_api_key, "Content-Type": "application/json"}
        with httpx.Client(transport=self.transport, timeout=30) as http:
            resp = http.post(url, json={"company_name": company}, headers=headers)
        try:
            body = resp.json()
        except ValueError:
            body = {"raw": resp.text[:500]}
        return {"_http": resp.status_code, "body": body}

    def verify(self, company: str, numbers: list[str] | None = None) -> IAFResult:
        numbers = [n for n in (numbers or []) if n]
        key = norm_name(company)
        raw = self._cache_get(key)
        cached = raw is not None
        if raw is None:
            if not self.configured():
                return IAFResult("not_configured", "automatic IAF lookup is not configured; use the free "
                                 "IAF website lookup and record your result in the Certificates tab")
            month_left, year_left = self.budget_left()
            if month_left <= 0 or year_left <= 0:
                return IAFResult("budget_exhausted",
                                 f"IAF credit budget used up (month left {month_left}, year left {year_left})")
            try:
                raw = self._call(company)
            except httpx.HTTPError as e:
                return IAFResult("error", f"IAF request failed: {e}")
            code = raw["_http"]
            blob = json.dumps(raw["body"])
            if "insufficient_credit" in blob:
                return IAFResult("budget_exhausted", "IAF reports insufficient credit on the account")
            if code in (401, 403):
                return IAFResult("error", f"IAF rejected the API key (HTTP {code})")
            if code == 429 or code >= 500:
                return IAFResult("error", f"IAF unavailable (HTTP {code})")
            if code not in (200, 404):
                return IAFResult("error", f"unexpected IAF response (HTTP {code})")
            self._cache_put(key, raw)
            if code == 200 and "exactly_matched" in blob:
                self._record_credit(company)
        return self._interpret(raw, numbers, cached)

    @staticmethod
    def _interpret(raw: dict, numbers: list[str], cached: bool) -> IAFResult:
        blob = json.dumps(raw.get("body"))
        if raw.get("_http") == 404 or "exactly_matched" not in blob:
            loose = "loosely_matched" in blob
            return IAFResult("not_found", "only a loose match in IAF (not counted)" if loose
                             else "company not found in IAF CertSearch", cached=cached)
        flat = norm_number(blob)
        confirmed = [n for n in numbers if norm_number(n) and norm_number(n) in flat]
        if numbers and confirmed:
            return IAFResult("verified", "company matched exactly and certificate number found in IAF record",
                             confirmed, cached)
        if numbers:
            return IAFResult("company_found", "company matched in IAF but the claimed number was not found", [], cached)
        return IAFResult("company_found", "company matched in IAF; no certificate number to compare", [], cached)
