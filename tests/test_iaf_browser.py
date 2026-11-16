"""IAF website evidence, login gating, cache isolation, and local controls."""
import json

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import connect, now
from app.iaf_browser import BASE, BrowserWorker, Paused, apply_result, parse_certificate
from app.main import app
from app.models import CertClaim, SupplierExtraction
from app.store import get_supplier, upsert_supplier

SUP = {"name": "RRR Steel Rolling Mills Pvt Ltd", "city": "Vadodara", "state": "Gujarat"}
URL = BASE + "/certification/9vsBmXovBKNwWq6kvcAFn7Mg"
TEXT = """CONFIRMATION OF CERTIFICATE
The Certification Body of Quality Control Certification
hereby certifies that
M/S RRR STEEL ROLLING MILLS PRIVATE LIMITED
405B TOWER, ALKAPURI ARCADE, R C DUTT ROAD, VADODARA, GUJARAT, 390007, India
has been assessed and certified as meeting the requirements of
Standard
ISO 9001:2015
Quality Management System
Status
Active
Certificate Information
Certificate Number
QCC/6EF4/0925
Country/Economy
India
Last Updated At
August 13, 2026
Scope of Registration
Deals in TMT Bars.
Sites (1)
"""


def test_parses_actual_visible_page_fields_without_inventing_expiry():
    rec = parse_certificate(TEXT, URL, SUP)
    assert rec["number"] == "QCC/6EF4/0925"
    assert rec["issuer"] == "Quality Control Certification"
    assert rec["last_updated"] == "August 13, 2026"
    assert rec["scope"] == "Deals in TMT Bars."
    assert rec["expiry"] is None


@pytest.mark.parametrize("text,url", [
    (TEXT.replace("VADODARA", "RAIPUR"), URL),
    (TEXT.replace("M/S RRR", "M/S XYZ"), URL),
    (TEXT.replace("\nActive\n", "\nInactive\n"), URL),
    (TEXT.replace("QCC/6EF4/0925", "Q*********5"), URL),
    (TEXT + "Expiry Date\nJanuary 01, 2020\n", URL),
    (TEXT, "https://attacker.test/certification/test"),
])
def test_incomplete_or_mismatched_evidence_never_verifies(text, url):
    assert parse_certificate(text, url, SUP) is None


def test_login_required_prevents_submitting_a_company_search(monkeypatch):
    worker = BrowserWorker()
    class Body:
        def wait_for(self): pass
        def inner_text(self): return "Log in to IAF CertSearch"
    class Page:
        url = BASE + "/login"
        def locator(self, selector): return Body()
        def get_by_role(self, *args, **kwargs):
            pytest.fail("No search controls may be used before login is confirmed")
    worker.page = Page()
    monkeypatch.setattr(worker, "_open", lambda: None)
    monkeypatch.setattr(worker, "_goto", lambda url: None)
    result = worker._lookup(SUP)
    assert result["status"] == "login_required"
    assert result["certificates"] == []
    worker.pool.shutdown()


def test_cache_is_company_and_location_specific_and_does_not_open_browser(monkeypatch):
    worker = BrowserWorker()
    result = {"status": "matched", "certificates": [parse_certificate(TEXT, URL, SUP)], "checked_at": now()}
    with connect() as c:
        c.execute("INSERT INTO iaf_browser_cache VALUES (?, ?, ?)", (worker._cache_key(SUP), json.dumps(result), now()))
    monkeypatch.setattr(worker, "_open", lambda: pytest.fail("Cached evidence should not consume IAF access"))
    assert worker._lookup(SUP)["cached"]
    assert worker._cache_key(SUP) != worker._cache_key({**SUP, "city": "Raipur"})
    worker.pool.shutdown()


def test_budget_reserves_before_profile_navigation(monkeypatch):
    worker = BrowserWorker()
    monkeypatch.setattr(settings, "iaf_browser_monthly_limit", 1)
    worker._budget("First company")
    with pytest.raises(Paused, match="budget"):
        worker._budget("Second company")
    worker.pool.shutdown()


def test_saved_evidence_updates_claim_once_preserves_bis_and_has_source():
    sid = upsert_supplier(SupplierExtraction(is_manufacturer=True, company_name=SUP["name"], city="Vadodara", state="Gujarat",
        certifications=[CertClaim(standard="ISO 9001:2015"), CertClaim(standard="BIS: 1786:2008")]), "https://stallion.test")
    result = {"status": "matched", "certificates": [parse_certificate(TEXT, URL, SUP)], "checked_at": now()}
    assert apply_result(sid, result) == 1
    assert apply_result(sid, result) == 1
    certs = get_supplier(sid)["certifications"]
    assert len(certs) == 2
    iso = next(c for c in certs if c["standard"].startswith("ISO"))
    assert iso["method"] == "iaf_browser" and iso["status"] == "verified"
    assert iso["source_url"] == URL and "Expiry: not displayed" in iso["note"]
    assert next(c for c in certs if c["standard"].startswith("BIS"))["status"] == "claimed"


def test_browser_controls_refuse_remote_and_cross_origin_requests(monkeypatch):
    monkeypatch.setattr(settings, "iaf_browser_enabled", True)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
        assert client.post("/iaf-browser/connect", headers={"Origin": "https://attacker.test"}).status_code == 403
        assert client.post("/iaf-browser/connect", headers={"Host": "attacker.test"}).status_code == 403
    with TestClient(app) as client:
        assert client.post("/iaf-browser/connect").status_code == 403
