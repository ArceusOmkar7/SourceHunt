from app import qco, registry


def _csv(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_empty_table_means_not_checked():
    r = registry.check_nabcb("Anything")
    assert r["checked"] is False


def test_nabcb_match_and_miss(tmp_path):
    path = _csv(tmp_path, "nabcb.csv",
                "name,accreditation_no,valid_until\nTest Certifiers Pvt Ltd,CB-001,2099-01-01\n"
                "Old Body,CB-002,2001-01-01\n")
    assert registry.load_nabcb(path) == 2
    hit = registry.check_nabcb("TEST CERTIFIERS")
    assert hit["matched"] and hit["accreditation_no"] == "CB-001" and hit["expired"] is False
    assert registry.check_nabcb("Old Body")["expired"] is True
    miss = registry.check_nabcb("Totally Different Name")
    assert miss["checked"] and not miss["matched"]


def test_nabl_matches_by_certificate_number_first(tmp_path):
    path = _csv(tmp_path, "nabl.csv",
                "name,certificate_no,city,valid_until\nAlpha Metals Lab,TC-1234,Vadodara,2099-12-31\n")
    registry.load_nabl(path)
    assert registry.check_nabl("Some Other Name", "tc 1234")["matched"]
    assert registry.check_nabl("Alpha Metals Laboratory")["matched"]


def test_agent_cannot_misroute_certificates():
    from app.agents.certification import build_tools, ensure_checked
    from app.models import CertClaim, SupplierExtraction
    from app.store import get_supplier, upsert_supplier

    sid = upsert_supplier(SupplierExtraction(
        is_manufacturer=True, company_name="Acme",
        certifications=[CertClaim(standard="BIS licence", number="CM/L-7654321"),
                        CertClaim(standard="ISO 14001")]), "https://acme.test")
    tools = {t.name: t for t in build_tools(sid, iaf_enabled=False)}
    bis, iso = [c["id"] for c in get_supplier(sid)["certifications"]]

    assert "WRONG TOOL" in tools["check_lab_nabl"].invoke({"cert_id": bis})
    assert "WRONG TOOL" in tools["record_manual_followup"].invoke({"cert_id": iso})
    assert all(c["checked_at"] is None for c in get_supplier(sid)["certifications"])

    assert ensure_checked(sid, iaf_enabled=False) == 2
    after = {c["standard"]: c for c in get_supplier(sid)["certifications"]}
    assert after["BIS licence"]["method"] == "bis_manual" and "CM/L-7654321" in after["BIS licence"]["note"]
    assert after["ISO 14001"]["method"] != "no_route"


def test_qco_keyword_match(tmp_path):
    path = _csv(tmp_path, "qco.csv",
                "product,indian_standard,qco_ref\n"
                "Steel bars and wires for reinforcement of concrete,IS 1786,QCO-1\n"
                "Cooking gas stoves,IS 4246,QCO-2\n")
    qco.load_qco(path)
    hits = qco.find_qco(["steel rods", "TMT bars"])
    assert hits and hits[0]["indian_standard"] == "IS 1786"
    assert qco.find_qco(["forged flanges"]) == []
