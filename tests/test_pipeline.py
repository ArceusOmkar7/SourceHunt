"""End-to-end run with Exa, the extraction LLM and IAF replaced by fakes."""
import pytest

from app import qco, registry
from app.agents import certification, discovery
from app.agents.graph import run_pipeline
from app.config import settings
from app.iaf import IAFResult
from app.models import CertClaim, OrderRequest, SupplierExtraction
from app.results import build_results, render_text
from app.runs import create_run

PAGES = {
    "https://alpha-steels.test": SupplierExtraction(
        is_manufacturer=True, company_name="Alpha Steels Pvt Ltd", city="Vadodara", state="Gujarat",
        products=["TMT steel rods", "steel rods"], materials=["Fe 500D"],
        certifications=[CertClaim(standard="ISO 9001:2015", number="QMS-12345", issuer="Test Certifiers"),
                        CertClaim(standard="BIS licence", number="CM/L-7654321")]),
    "https://beta-rods.test": SupplierExtraction(
        is_manufacturer=True, company_name="Beta Rods", city="Makarpura, Vadodara",
        products=["steel rods"], certifications=[]),
    "https://gamma-surat.test": SupplierExtraction(
        is_manufacturer=True, company_name="Gamma Surat Steel", city="Surat", state="Gujarat",
        products=["steel rods"], certifications=[CertClaim(standard="ISO 9001", number="QMS-55555")]),
    "https://directory.test": SupplierExtraction(is_manufacturer=False, company_name="Steel Directory"),
}


class FakeIAF:
    def verify(self, company, numbers=None):
        if company.startswith("Alpha"):
            return IAFResult("verified", "number found in IAF record", list(numbers or []))
        return IAFResult("not_found", "company not found in IAF CertSearch")


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "max_suppliers_per_run", 4)
    monkeypatch.setattr(discovery, "search", lambda q, **kw: [
        {"title": u, "url": u, "snippet": ""} for u in [*PAGES, "https://www.indiamart.com/x"]])
    monkeypatch.setattr(discovery, "read_page", lambda url, **kw: f"page text for {url}")
    monkeypatch.setattr(discovery, "extract_supplier", lambda text, url: PAGES[url])
    monkeypatch.setattr(certification, "IAFClient", FakeIAF)
    (tmp_path / "nabcb.csv").write_text("name,accreditation_no,valid_until\nTest Certifiers Pvt Ltd,CB-1,2099-01-01\n")
    (tmp_path / "qco.csv").write_text("product,indian_standard,qco_ref\nSteel bars for reinforcement,IS 1786,Q1\n")
    registry.load_nabcb(tmp_path / "nabcb.csv")
    qco.load_qco(tmp_path / "qco.csv")


def test_full_run_recommends_the_verified_local_supplier(world):
    # The LLM normally supplies the alternative product names; QCO matching depends on them.
    order = OrderRequest(product="steel rods", product_terms=["TMT bars", "steel round bars"],
                         city="Vadodara", state="Gujarat")
    run_id = create_run("steel rods in Vadodara", order.model_dump())
    run_pipeline(run_id)
    res = build_results(run_id)

    assert res["run"]["status"] == "done", res["run"]["error"]
    assert res["order"]["city"] == "Vadodara" and res["order"]["state"] == "Gujarat"
    assert "BIS" in res["required_certifications"] and res["qco_matches"][0]["indian_standard"] == "IS 1786"

    names = [s["name"] for s in res["suppliers"]]
    assert names[0] == "Alpha Steels Pvt Ltd" and "Gamma Surat Steel" not in names
    assert "Steel Directory" not in names and res["excluded_by_location"] == 1

    alpha = res["suppliers"][0]
    iso, bis = alpha["certifications"]
    assert iso["status"] == "verified" and iso["method"] == "iaf_api" and iso["issuer_accredited"] == 1
    assert bis["status"] == "unverifiable" and "CM/L-7654321" in bis["note"]
    assert alpha["manual_followups"] and alpha["rfq"].startswith("Subject: Request for quotation")

    rec = res["recommendation"]
    assert rec["best_supplier_id"] == alpha["supplier_id"] and "Alpha Steels" in rec["text"]
    assert any("unknown until the supplier replies" in c for c in rec["caveats"])
    assert "RECOMMENDATION" in render_text(res)


def test_run_survives_missing_services():
    run_id = create_run("steel rods in Vadodara")
    run_pipeline(run_id)
    res = build_results(run_id)
    assert res["run"]["status"] == "done" and res["suppliers"] == []
    assert res["recommendation"]["best_supplier_id"] is None
