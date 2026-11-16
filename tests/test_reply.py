from fastapi.testclient import TestClient

from app.main import app
from app.models import CertClaim, SupplierExtraction
from app.store import get_supplier, upsert_supplier


def _supplier(certs=()):
    ex = SupplierExtraction(is_manufacturer=True, company_name="Acme Steels", city="Vadodara",
                            products=["steel rods"], certifications=list(certs))
    return upsert_supplier(ex, "https://acme.test")


def test_reply_fills_the_claim_and_checks_it():
    sid = _supplier([CertClaim(standard="BIS licence")])
    with TestClient(app) as client:
        r = client.post(f"/suppliers/{sid}/certifications",
                        json={"standard": "BIS licence", "number": "CM/L-1234567"})
        cert = r.json()["certification"]
    certs = get_supplier(sid)["certifications"]
    assert len(certs) == 1 and cert["number"] == "CM/L-1234567" and cert["source_url"] == "supplier reply"
    assert cert["method"] == "bis_manual" and "BIS Care" in cert["note"]


def test_bad_bis_number_is_explained():
    sid = _supplier()
    with TestClient(app) as client:
        cert = client.post(f"/suppliers/{sid}/certifications",
                           json={"standard": "BIS licence", "number": "IS 1786"}).json()["certification"]
    assert "not in BIS licence format" in cert["note"]


def test_iso_reply_runs_the_issuer_check_and_survives_a_reread():
    sid = _supplier([CertClaim(standard="ISO 9001")])
    with TestClient(app) as client:
        client.post("/admin/load/nabcb", files={"file": ("n.csv", b"name,accreditation_no\nExample Certifiers,CB-1\n")})
        cert = client.post(f"/suppliers/{sid}/certifications",
                           json={"standard": "ISO 9001:2015", "number": "QMS-1", "issuer": "Example Certifiers"}
                           ).json()["certification"]
        assert cert["issuer_accredited"] == 1 and cert["checked_at"]
        assert client.post("/suppliers/99999/certifications", json={"standard": "ISO 9001"}).status_code == 404
    _supplier([CertClaim(standard="ISO 9001")])  # the website is read again
    numbers = [c["number"] for c in get_supplier(sid)["certifications"]]
    assert "QMS-1" in numbers


def test_health_lists_sources_and_iaf_export_all():
    _supplier()
    with TestClient(app) as client:
        h = client.get("/health").json()
        assert "nabl_live" in h["sources"] and h["sources"]["iaf_trial_url"].startswith("https://")
        csv = client.get("/iaf-export")
        assert csv.status_code == 200 and "Acme Steels" in csv.text
