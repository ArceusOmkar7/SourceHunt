import json

import pytest
from fastapi.testclient import TestClient

from app import supplier_locations as loc
from app.main import app
from app.models import SupplierExtraction
from app.store import get_supplier, upsert_supplier


def test_location_uses_published_coordinates_and_address():
    page = '<script type="application/ld+json">' + json.dumps({
        "@type": "LocalBusiness", "geo": {"latitude": "22.295045", "longitude": "73.203916"},
        "address": {"streetAddress": "1st Floor, Loha Bhavan", "addressLocality": "Vadodara", "postalCode": "390001"}
    }) + '</script>'
    result = loc.parse_location(page, "https://acme.test/contact")
    assert result["status"] == "coordinates"
    assert result["latitude"] == 22.295045 and result["longitude"] == 73.203916
    assert "Loha Bhavan" in result["address"]
    assert result["source_url"] == "https://acme.test/contact"


def test_missing_or_invalid_coordinates_never_become_city_pins():
    assert loc.parse_location("We are in Vadodara", "https://acme.test")["status"] == "not_found"
    page = '<script type="application/ld+json">{"geo":{"latitude":200,"longitude":73}}</script>'
    assert loc.parse_location(page, "https://acme.test")["status"] == "not_found"


def test_supplier_map_iframe_is_preserved_only_for_allowed_hosts():
    result = loc.parse_location('<iframe src="https://www.google.com/maps/embed?pb=published"></iframe>', "https://acme.test")
    assert result["status"] == "supplier_map" and "pb=published" in result["embed_url"]
    result = loc.parse_location('<iframe src="https://google.com.evil.test/maps/embed?pb=fake"></iframe>', "https://acme.test")
    assert result["status"] == "not_found"


def test_manufacturing_address_is_preferred_to_office_text():
    result = loc.parse_location('<h3>Corporate Office</h3><p>601 Rcube Towers, Vadodara</p>'
                                '<h3>Manufacturing Plant</h3><p>Village Paldi, Vadodara-391510, Gujarat</p>', "https://acme.test/contact")
    assert result["status"] == "address" and result["address"].startswith("Village Paldi")


def test_multiline_factory_address_is_kept_complete():
    result = loc.parse_location('<h3>Manufacturing Plant</h3><p>Village Paldi, Khakhariya State Highway,</p>'
                                '<p>Nr. Hotel Darshan, Via Jarod, Vadodara-391510, Gujarat</p>'
                                '<h3>Corporate Office</h3><p>601 Rcube Towers, Vadodara</p>',
                                "https://acme.test/contact", "Vadodara")
    assert "391510" in result["address"] and "Rcube" not in result["address"]


def test_lookup_follows_contact_link_and_caches_result(monkeypatch):
    sid = upsert_supplier(SupplierExtraction(is_manufacturer=True, company_name="Acme", city="Vadodara"), "https://acme.test")
    calls = []
    def read(url):
        calls.append(url)
        if "contact" in url:
            return '<h3>Manufacturing Plant</h3><p>Plot 123, Industrial Road, Vadodara 390010</p>', url
        return '<a href="/contact">Contact</a>', url
    monkeypatch.setattr(loc, "_read", read)
    result = loc.locate_supplier(get_supplier(sid))
    assert result["status"] == "address" and "z=17" in result["embed_url"]
    assert "Plot+123" in result["embed_url"] and result["source_url"].endswith("contact")
    loc.locate_supplier(get_supplier(sid))
    assert len(calls) == 2


def test_location_endpoint_and_unavailable_source(monkeypatch):
    sid = upsert_supplier(SupplierExtraction(is_manufacturer=True, company_name="Acme", city="Vadodara"), "https://acme.test")
    monkeypatch.setattr(loc, "_read", lambda url: (_ for _ in ()).throw(ValueError("blocked")))
    with TestClient(app) as client:
        result = client.get(f"/suppliers/{sid}/location").json()
        assert result["status"] == "not_found" and "latitude" not in result
        assert result["source_url"] is None and "Acme" in result["embed_url"]
        assert client.get("/suppliers/99999/location").status_code == 404


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://127.0.0.1/private", "https://user:secret@example.com"])
def test_location_reader_rejects_private_and_credential_urls(url):
    with pytest.raises(ValueError):
        loc._public_url(url)
