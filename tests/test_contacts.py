import sqlite3

from fastapi.testclient import TestClient

from app.config import settings
from app.db import init_db
from app.extract import ground
from app.main import app
from app.models import CertClaim, SupplierExtraction
from app.store import get_supplier, upsert_supplier


def test_contacts_are_grounded_in_published_text():
    facts = SupplierExtraction(is_manufacturer=True, email="invented@example.com", phone="+91 98765 43210")
    result = ground(facts, "Email sales@acme.test. Call +91 (98765) 43210.")
    assert result.email == "sales@acme.test"
    assert result.phone == "+91 98765 43210"
    result = ground(result, "No contact details here.")
    assert result.email is None and result.phone is None


def test_email_survives_storage_and_is_exposed_by_api():
    facts = SupplierExtraction(is_manufacturer=True, company_name="Acme", email="sales@acme.test")
    sid = upsert_supplier(facts, "https://acme.test")
    with TestClient(app) as client:
        assert client.get(f"/suppliers/{sid}").json()["email"] == "sales@acme.test"
    # A page without contacts should not erase earlier published details.
    upsert_supplier(SupplierExtraction(is_manufacturer=True, company_name="Acme"), "https://acme.test/about")
    assert get_supplier(sid)["email"] == "sales@acme.test"


def test_existing_database_gains_email_without_losing_supplier(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE suppliers (id INTEGER PRIMARY KEY, domain TEXT UNIQUE, name TEXT, website TEXT, city TEXT, state TEXT, phone TEXT, updated_at TEXT)")
        conn.execute("INSERT INTO suppliers (id, domain, name) VALUES (1, 'acme.test', 'Acme')")
    monkeypatch.setattr(settings, "db_path", path)
    init_db()
    init_db()
    assert get_supplier(1)["name"] == "Acme"
    assert get_supplier(1)["email"] is None


def test_iaf_manual_check_works_without_api_and_keeps_evidence():
    sid = upsert_supplier(SupplierExtraction(is_manufacturer=True, company_name="Acme", certifications=[
        CertClaim(standard="ISO 9001:2015", number="ACME-123")]), "https://acme.test")
    cert_id = get_supplier(sid)["certifications"][0]["id"]
    with TestClient(app) as client:
        cert = client.post(f"/certifications/{cert_id}/manual-check", json={
            "result": "confirmed", "note": "IAF profile: company and number match, active status checked."
        }).json()["certification"]
        assert cert["status"] == "verified" and cert["method"] == "manual_iso"
        assert "confirmed by you" in cert["note"] and "IAF profile" in cert["note"]
        reset = client.post(f"/certifications/{cert_id}/manual-check", json={"result": "reset"}).json()["certification"]
        assert reset["status"] == "claimed"
