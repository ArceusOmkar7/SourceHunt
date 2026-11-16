from urllib.parse import parse_qs

import httpx
import pytest

from app.agents import certification
from app.config import settings
from app.models import CertClaim, SupplierExtraction
from app.sources import nabl_live
from app.sources.nabl_live import NablClient, canonical_number
from app.store import get_supplier, upsert_supplier

PAGE = '<script>var nablLabsVars = {"ajaxurl":"x","nonce":"abc123"};</script>'
VEELINE = {"certificate_number": "TC-16060", "cab_name": "TESTING LABORATORY, VEELINE INDUSTRIES LIMITED",
           "status": "Accreditation Certificate Approved and Issued", "validity": "13/05/2025 - 12/05/2099",
           "field": "Testing", "city": "Bardoli", "state": "Gujarat", "phone": "999", "email": "a@b.c"}


def _server(calls, certs=None, labs=None, down=False):
    certs = certs if certs is not None else {"TC-16060": VEELINE}

    def handler(request: httpx.Request):
        calls.append(request)
        if down:
            return httpx.Response(503)
        if request.method == "GET":
            return httpx.Response(200, text=PAGE)
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert form["nonce"] == "abc123"
        if form["action"] == "nabl_verify_certificate":
            rec = certs.get(form["certificate_number"])
            return httpx.Response(200, json={"success": True, "data": {"found": bool(rec), "certificate": rec}})
        return httpx.Response(200, json={"success": True, "data": {"items": labs or []}})

    return httpx.MockTransport(handler)


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(settings, "nabl_live", True)
    monkeypatch.setattr(nabl_live.time, "sleep", lambda s: None)

    def use(transport):
        monkeypatch.setattr(certification, "NablClient", lambda: NablClient(transport=transport))
    return use


def _supplier(name, number="", standard="NABL accredited lab"):
    ex = SupplierExtraction(is_manufacturer=True, company_name=name, city="Bardoli",
                            certifications=[CertClaim(standard=standard, number=number)])
    sid = upsert_supplier(ex, f"https://{name.split()[0].lower()}.test")
    return get_supplier(sid)["certifications"][0]["id"], sid


def test_canonical_number():
    assert canonical_number("NABL Cert No. tc 16060") == "TC-16060"
    assert canonical_number("CC/3691") == "CC-3691"
    assert canonical_number("ISO 9001") is None


def test_number_lookup_is_cached_and_drops_contact_details():
    calls = []
    client = NablClient(transport=_server(calls))
    first = client.verify_number("TC 16060")
    again = client.verify_number("TC-16060")
    assert first.status == "found" and again.cached and len(calls) == 2  # one page load + one lookup
    assert "phone" not in first.record and "email" not in first.record


def test_real_number_of_the_same_company_is_verified(live):
    live(_server([]))
    cid, sid = _supplier("Veeline Industries Ltd", "TC-16060")
    certification.check_lab(cid)
    cert = get_supplier(sid)["certifications"][0]
    assert cert["status"] == "verified" and cert["method"] == "nabl_live" and "valid until 12/05/2099" in cert["note"]


def test_unknown_number_is_a_mismatch(live):
    live(_server([]))
    cid, sid = _supplier("Veeline Industries Ltd", "TC-99999")
    certification.check_lab(cid)
    assert get_supplier(sid)["certifications"][0]["status"] == "mismatch"


def test_someone_elses_number_is_not_verified(live):
    live(_server([]))
    cid, sid = _supplier("Acme Steels", "TC-16060")
    msg = certification.check_lab(cid)
    cert = get_supplier(sid)["certifications"][0]
    assert cert["status"] == "claimed" and "belongs to" in cert["note"] and "another organisation" in msg


def test_expired_accreditation_is_a_mismatch(live):
    old = {**VEELINE, "validity": "01/01/2015 - 31/12/2019"}
    live(_server([], certs={"TC-16060": old}))
    cid, sid = _supplier("Veeline Industries Ltd", "TC-16060")
    certification.check_lab(cid)
    assert get_supplier(sid)["certifications"][0]["status"] == "mismatch"


def test_lab_found_by_name_when_no_number(live):
    live(_server([], labs=[VEELINE]))
    cid, sid = _supplier("Veeline Industries Limited")
    certification.check_lab(cid)
    assert get_supplier(sid)["certifications"][0]["status"] == "verified"


def test_site_down_falls_back_to_manual(live):
    live(_server([], down=True))
    cid, sid = _supplier("Veeline Industries Limited")
    certification.check_lab(cid)
    cert = get_supplier(sid)["certifications"][0]
    assert cert["status"] == "unverifiable" and cert["method"] == "nabl_manual"
