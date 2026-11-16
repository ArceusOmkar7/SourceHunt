import pytest

from app.marketplace import certification_hints, marketplace_leads, seller_name
from app.models import OrderRequest


@pytest.mark.parametrize("url,title,name", [
    ("https://www.tradeindia.com/acme-steels-12345/about-us.html", "", "Acme Steels"),
    ("https://www.tradeindia.com/products/rod-123.html", "Steel Rod at Best Price | Acme Steels", "Acme Steels"),
    ("https://www.exportersindia.com/acme-steels/", "", "Acme Steels"),
    ("https://www.exportersindia.com/vadodara/steel-rods.htm", "", None),
    ("https://www.exportersindia.com/indian-suppliers/steel.htm", "", None),
    ("https://www.exportersindia.com/product-detail/steel-rods-3880669.htm", "Steel rods", None),
    ("https://www.tradeindia.com/vadodara/steel-rods-city-123.html", "", None),
    ("https://www.tradeindia.com/products/rod-123.html", "Steel Rod", None),
    ("https://tradeindia.com.attacker.test/acme-steels-123/", "", None),
])
def test_only_identifiable_seller_results_are_kept(url, title, name):
    assert seller_name(url, title) == name


def test_hints_are_narrow_and_do_not_confuse_product_standards_or_negative_claims():
    assert certification_hints("ISO 9001:2015 and ISO 14001-2015 certified") == ["ISO 9001:2015", "ISO 14001:2015"]
    assert certification_hints("Tolerance ISO 2768") == []
    assert certification_hints("not certified to ISO 9001:2015") == []


def test_sources_are_balanced_deduplicated_and_keep_claim_provenance(monkeypatch):
    def search(query, **kwargs):
        if "site:indiamart.com" in query:
            return [{"url": "https://www.indiamart.com/acme-steels/", "title": "Acme", "snippet": "ISO 9001:2015 certified"}]
        if "site:tradeindia.com" in query:
            return [{"url": "https://www.tradeindia.com/beta-metals-123/", "title": "Beta", "snippet": "ISO 14001:2015"}]
        return [{"url": "https://www.exportersindia.com/acme-steels/", "title": "Acme", "snippet": "ISO 9001:2015"}]
    monkeypatch.setattr("app.marketplace.search", search)
    leads = marketplace_leads(OrderRequest(product="steel rods", city="Vadodara"))
    assert len(leads) == 2
    assert [s["platform"] for s in leads[0]["sources"]] == ["IndiaMART", "ExportersIndia"]
    assert leads[0]["sources"][0]["certification_hints"] == ["ISO 9001:2015"]
    assert "status" not in leads[0]  # Search snippets cannot award verification.


def test_one_platform_failure_does_not_suppress_the_others(monkeypatch):
    def search(query, **kwargs):
        if "site:indiamart.com" in query:
            raise RuntimeError("unavailable")
        return [{"url": "https://www.tradeindia.com/beta-metals-123/", "title": "Beta", "snippet": ""}]
    monkeypatch.setattr("app.marketplace.search", search)
    leads = marketplace_leads(OrderRequest(product="steel rods", city="Vadodara"))
    assert len(leads) == 1 and leads[0]["sources"][0]["platform"] == "TradeIndia"


def test_listing_claims_require_matching_supplier_identity_and_never_verify():
    from app.marketplace import record_hints
    from app.models import SupplierExtraction
    from app.store import get_supplier, upsert_supplier
    sid = upsert_supplier(SupplierExtraction(is_manufacturer=True, company_name="Steel Lines Pvt Ltd", city="Vadodara"), "https://steellines.test")
    source = {"platform": "IndiaMART", "url": "https://www.indiamart.com/steellines/profile.html", "certification_hints": ["ISO 9001:2008"]}
    assert record_hints(sid, [{"name": "Unrelated Supplier", "sources": [source]}]) == 0
    assert record_hints(sid, [{"name": "Steellines", "sources": [source]}]) == 1
    assert record_hints(sid, [{"name": "Steellines", "sources": [source]}]) == 0
    cert = get_supplier(sid)["certifications"][0]
    assert cert["status"] == "claimed" and cert["number"] == ""
    assert cert["source_url"] == source["url"] and cert["method"] == "marketplace_index"
