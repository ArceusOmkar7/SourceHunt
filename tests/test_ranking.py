from app.models import CertClaim, OrderRequest, SupplierExtraction
from app.ranking import cert_key, location_status, rank_run, score_supplier
from app.runs import create_run
from app.store import get_supplier, link_run, update_cert, upsert_supplier


def _supplier(url, name, city, products, certs=()):
    ex = SupplierExtraction(is_manufacturer=True, company_name=name, city=city, products=products,
                            certifications=list(certs))
    return upsert_supplier(ex, url)


ORDER = OrderRequest(product="steel rods", city="Vadodara", state="Gujarat")


def test_location_statuses():
    def st(city, state=None):
        return location_status({"city": city, "state": state}, ORDER)

    assert st("Vadodara") == "match" and st("Baroda, Gujarat") == "match"
    assert st("Makarpura, Vadodara") == "match" and st("Waghodia") == "nearby"
    assert st("Surat", "Gujarat") == "state" and st("Pune", "Maharashtra") == "other"
    assert st(None) == "unknown"


def test_location_limited_search_excludes_raipur_and_unknown_locations():
    for city, state in (("Raipur", "Chhattisgarh"), (None, None), ("Surat", "Gujarat")):
        supplier = {"name": "Steel Supplier", "city": city, "state": state, "facts": [], "certifications": []}
        assert score_supplier(supplier, ORDER, [])["excluded"]
    for city in ("Vadodara", "Baroda", "Waghodia"):
        supplier = {"name": "Steel Supplier", "city": city, "state": "Gujarat", "facts": [], "certifications": []}
        assert not score_supplier(supplier, ORDER, [])["excluded"]


def test_cert_keys():
    assert cert_key("ISO 9001:2015") == cert_key("9001") == "9001"
    assert cert_key("BIS licence") == cert_key("ISI mark") == cert_key("CM/L-123") == "bis"


def test_verified_beats_claimed_and_strict_mode_excludes_other_cities():
    run_id = create_run("steel rods in Vadodara")
    a = _supplier("https://a.test", "A Steels", "Vadodara", ["steel rods"],
                  [CertClaim(standard="ISO 9001", number="QMS-12345")])
    b = _supplier("https://b.test", "B Steels", "Vadodara", ["steel rods"],
                  [CertClaim(standard="ISO 9001", number="QMS-99999")])
    c = _supplier("https://c.test", "C Steels", "Pune", ["steel rods"],
                  [CertClaim(standard="ISO 9001", number="QMS-55555")])
    for sid in (a, b, c):
        link_run(run_id, sid)
    update_cert(get_supplier(a)["certifications"][0]["id"], status="verified", method="iaf_api")

    ranked = rank_run(run_id, ORDER, ["ISO 9001"])
    assert [r["supplier"]["name"] for r in ranked] == ["A Steels", "B Steels", "C Steels"]
    assert ranked[0]["total"] > ranked[1]["total"]
    assert ranked[2]["excluded"] and ranked[2]["rank"] is None
    assert ranked[0]["rank"] == 1 and ranked[1]["rank"] == 2


def test_rereading_a_site_replaces_stale_claims_but_keeps_verified_certificates():
    sid = _supplier("https://f.test", "F Steels", "Vadodara", ["old product"],
                    [CertClaim(standard="ISO 9001", number="QMS-11111"),
                     CertClaim(standard="BIS licence", number="BIS: 1786:2008")])
    iso = next(c for c in get_supplier(sid)["certifications"] if c["standard"] == "ISO 9001")
    update_cert(iso["id"], status="verified", method="iaf_api")

    _supplier("https://f.test", "F Steels", "Vadodara", ["new product"],
              [CertClaim(standard="BIS licence", number="CM/L-7654321")])
    after = get_supplier(sid)
    assert [(c["standard"], c["number"], c["status"]) for c in after["certifications"]] == [
        ("ISO 9001", "QMS-11111", "verified"), ("BIS licence", "CM/L-7654321", "claimed")]
    assert [f["value"] for f in after["facts"] if f["field"] == "product"] == ["new product"]


def test_unrecognised_registrations_earn_no_certificate_points():
    sid = _supplier("https://e.test", "E Steels", "Vadodara", ["steel rods"],
                    [CertClaim(standard="Trade licence", number="TL-123456")])
    assert score_supplier(get_supplier(sid), ORDER, [])["certificates"]["points"] == 0


def test_missing_required_certificate_scores_zero_points():
    s = _supplier("https://d.test", "D Steels", "Vadodara", ["steel rods"])
    score = score_supplier(get_supplier(s), ORDER, ["ISO 9001"])
    assert score["certificates"]["points"] == 0
    assert score["unknown_until_rfq"] == ["capacity", "lead_time", "price"]
