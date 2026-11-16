import json

from app import iaf_bulk
from app.marketplace import marketplace_leads, storefront_name
from app.models import CertClaim, OrderRequest, SupplierExtraction
from app.runs import create_run
from app.store import get_supplier, link_run, upsert_supplier


def _supplier(url, name, certs=()):
    ex = SupplierExtraction(is_manufacturer=True, company_name=name, city="Vadodara", products=["steel rods"],
                            certifications=list(certs))
    return upsert_supplier(ex, url)


def test_export_lists_run_suppliers_and_defuses_formulas():
    run_id = create_run("steel rods in Vadodara")
    link_run(run_id, _supplier("https://a.test", "Acme Steels Pvt Ltd"))
    link_run(run_id, _supplier("https://b.test", "=HYPERLINK(\"http://evil\")"))
    lines = iaf_bulk.export_companies(run_id).splitlines()
    assert lines[0] == "Company Name,Country,City,Website,Reference"
    assert lines[1].startswith("Acme Steels Pvt Ltd,India,Vadodara,https://a.test,")
    assert lines[2].startswith("'=HYPERLINK") or lines[2].startswith('"\'=HYPERLINK')
    _supplier("https://c.test", "Not In This Run Ltd")
    assert len(iaf_bulk.export_companies(run_id).splitlines()) == 3
    assert len(iaf_bulk.export_companies().splitlines()) == 4


def test_matching_certificate_number_verifies_the_claim():
    sid = _supplier("https://a.test", "Acme Steels Pvt Ltd", [CertClaim(standard="ISO 9001", number="QMS 12345")])
    csv_text = ("Company Name,Match Status,Standard,Certificate Number,Certification Body,Expiry Date,Status\n"
                "Acme Steels Private Limited,Exact,ISO 9001:2015,QMS-12345,Example CB,2099-01-01,Active\n")
    res = iaf_bulk.apply_export(csv_text)
    cert = get_supplier(sid)["certifications"][0]
    assert res["verified"] == 1 and res["matched_suppliers"] == 1
    assert cert["status"] == "verified" and cert["method"] == "iaf_bulk" and cert["issuer_accredited"] == 1


def test_unnumbered_claim_gets_the_number_from_iaf():
    sid = _supplier("https://a.test", "Acme Steels", [CertClaim(standard="ISO 9001")])
    iaf_bulk.apply_export("company_name,standard,certificate_number,certification_body\n"
                          "Acme Steels,ISO 9001:2015,QMS-777,Example CB\n")
    certs = get_supplier(sid)["certifications"]
    assert len(certs) == 1 and certs[0]["number"] == "QMS-777" and certs[0]["status"] == "verified"


def test_certificate_not_claimed_is_added_as_verified():
    sid = _supplier("https://a.test", "Acme Steels")
    res = iaf_bulk.apply_export("Company Name,Standard,Certificate Number\nAcme Steels,ISO 14001:2015,EMS-1\n")
    certs = get_supplier(sid)["certifications"]
    assert res["added"] == 1 and certs[0]["status"] == "verified" and certs[0]["source_url"] == iaf_bulk.SOURCE


def test_suspended_or_expired_certificate_is_a_mismatch_not_a_verification():
    a = _supplier("https://a.test", "Acme Steels", [CertClaim(standard="ISO 9001", number="Q-1")])
    b = _supplier("https://b.test", "Bharat Rods", [CertClaim(standard="ISO 9001", number="Q-2")])
    res = iaf_bulk.apply_export(
        "Company Name,Standard,Certificate Number,Expiry Date,Status\n"
        "Acme Steels,ISO 9001,Q-1,2099-01-01,Suspended\n"
        "Bharat Rods,ISO 9001,Q-2,2001-01-01,Active\n")
    assert res["problems"] == 2 and res["verified"] == 0
    assert get_supplier(a)["certifications"][0]["status"] == "mismatch"
    assert get_supplier(b)["certifications"][0]["status"] == "mismatch"


def test_company_found_without_number_proves_nothing():
    sid = _supplier("https://a.test", "Acme Steels", [CertClaim(standard="ISO 9001")])
    res = iaf_bulk.apply_export("Company Name,Match Status\nAcme Steels,Exact\n")
    cert = get_supplier(sid)["certifications"][0]
    assert res["company_only"] == 1 and cert["status"] == "claimed" and "no certificate number" in cert["note"]


def test_loose_match_and_unknown_company_are_not_applied():
    sid = _supplier("https://a.test", "Acme Steels", [CertClaim(standard="ISO 9001", number="Q-1")])
    res = iaf_bulk.apply_export("Company Name,Match Status,Certificate Number\n"
                                "Acme Steels,Loose,Q-1\nSomebody Else Ltd,Exact,Z-9\n")
    assert get_supplier(sid)["certifications"][0]["status"] == "claimed"
    assert res["unmatched"] == ["Somebody Else Ltd"] and res["verified"] == 0


def test_json_with_nested_certificates():
    sid = _supplier("https://a.test", "Acme Steels", [CertClaim(standard="ISO 9001", number="Q-1")])
    data = {"data": [{"company": {"name": "Acme Steels"},
                      "certificates": [{"standard": "ISO 9001", "certificate_number": "Q-1"}]}]}
    res = iaf_bulk.apply_export(json.dumps(data))
    assert res["verified"] == 1 and get_supplier(sid)["certifications"][0]["status"] == "verified"


def test_reference_column_matches_a_renamed_company():
    sid = _supplier("https://a.test", "Acme Steels Vadodara", [CertClaim(standard="ISO 9001", number="Q-1")])
    res = iaf_bulk.apply_export(f"Company Name,Reference,Certificate Number\nAcme Steel Works,{sid},Q-1\n")
    assert res["matched_suppliers"] == 1


def test_storefront_names_come_from_the_address():
    assert storefront_name("https://www.indiamart.com/acme-steels/aboutus.html") == "Acme Steels"
    assert storefront_name("https://www.indiamart.com/proddetail/tmt-bar-123.html") is None
    assert storefront_name("https://dir.indiamart.com/impcat/tmt-bar.html") is None
    assert storefront_name("https://example.com/acme-steels/") is None


def test_marketplace_leads_keep_names_only(monkeypatch):
    monkeypatch.setattr("app.marketplace.search", lambda q, objective=None: [
        {"title": "x", "url": "https://www.indiamart.com/acme-steels/", "snippet": ""},
        {"title": "y", "url": "https://www.indiamart.com/proddetail/rod-1.html", "snippet": ""},
        {"title": "z", "url": "https://acme.test", "snippet": ""}])
    leads = marketplace_leads(OrderRequest(product="steel rods", city="Vadodara"))
    assert len(leads) == 1
    assert leads[0]["name"] == "Acme Steels" and leads[0]["city"] == "Vadodara"
    assert leads[0]["sources"][0]["platform"] == "IndiaMART"
