"""The official-page importers, run on small fixtures shaped like the real pages."""
import pytest
from fastapi.testclient import TestClient

from app import qco, registry
from app.certs import scheme_of
from app.db import connect, init_db
from app.main import app
from app.models import CertClaim, SupplierExtraction
from app.sources import bis, nabcb, refresh as refresh_mod
from app.sources.tables import SourceError
from app.store import get_supplier, upsert_supplier

BIS_TABLE = """
<table>
 <tr><td>Sr No.</td><td>IS No.</td><td>Product</td><td>Notification</td></tr>
 <tr><td colspan="4"><h1>Steel</h1></td></tr>
 <tr><td>1</td><td>IS 1786:2008</td><td>High strength deformed steel bars and wires for concrete reinforcement</td>
     <td rowspan="2">10. Steel and Steel Products (Quality Control) Order, 2020</td></tr>
 <tr><td>2</td><td>IS 2062:2011</td><td>Hot rolled medium and high tensile structural steel</td></tr>
 <tr><td>3</td><td>IS 3000</td><td>Something with no order block</td></tr>
 <tr><td></td><td>IS 1165</td><td>Milk-powder <b>De-notified from compulsory BIS certification</b></td><td>Food order</td></tr>
 <tr><td>4</td><td>IS 613:2000</td><td>Copper rods and bars for electrical purposes</td><td>97. Copper Products</td></tr>
 <tr><td>5</td><td>IS 12444:2020</td><td>Copper wire rods for electrical applications</td><td></td></tr>
</table>"""
BIS_HTML = BIS_TABLE * 3  # the real page repeats the list once per language/encoding variant

NABCB_HTML = """
<table><tr><td colspan="6"><h2>Quality Management Systems</h2></td></tr>
 <tr><td>S.No.</td><td>Certificate No.</td><td>Name of the Certification Bodies</td><td>Initial Issue date</td><td>Valid Upto</td></tr>
 <!-- <tr><td>1</td><td>QM000</td><td>Hidden Body Ltd</td><td>1 Jan 2001</td><td>1 Jan 2030</td></tr> -->
 <tr><td>1</td><td><a href="#">QM001</a></td><td>Alpha Certification Pvt Ltd</td><td>12 Sept 2002</td><td>11 Sept 2029</td></tr>
 <tr><td>2</td><td>QM002</td><td>Suspended Certifiers LLP</td><td>1 Jan 2010</td><td>1 Jan 2030 Accreditation Continues</td></tr>
</table>
<table><tr><td colspan="6"><h2>Environmental Management Systems</h2></td></tr>
 <tr><td>S.No.</td><td>Certificate No.</td><td>Name</td><td>Initial</td><td>Valid Upto</td></tr>
 <tr><td>1</td><td>QM001</td><td>Alpha Certification Pvt Ltd</td><td>1 Jan 2005</td><td>31 Dec 2028</td></tr>
 <tr><td>2</td><td>EM002</td><td>Environmental Only Services</td><td>1 Jan 2005</td><td>31 Dec 2028</td></tr>
</table>"""


def test_bis_parser_keeps_in_force_products_and_carries_the_order_across_rowspan():
    products, denotified = bis.parse(BIS_HTML)
    by_is = {p["indian_standard"]: p for p in products}
    assert denotified == 3 and "IS 1165" not in by_is          # one de-notified row in each of the 3 copies
    assert len(products) == 5                                   # the three copies merge by IS number
    assert "Steel and Steel Products" in by_is["IS 1786:2008"]["qco_ref"]
    assert by_is["IS 2062:2011"]["qco_ref"] == by_is["IS 1786:2008"]["qco_ref"]   # rowspan carried down
    assert by_is["IS 3000"]["qco_ref"] == ""                                       # ... but only for its block
    assert by_is["IS 12444:2020"]["qco_ref"] == ""


def test_nabcb_parser_skips_hidden_rows_and_normalises_dates():
    rows = nabcb.parse(NABCB_HTML)
    assert [r["name"] for r in rows] == ["Alpha Certification Pvt Ltd", "Suspended Certifiers LLP",
                                         "Alpha Certification Pvt Ltd", "Environmental Only Services"]
    first = rows[0]
    assert first == {"name": "Alpha Certification Pvt Ltd", "accreditation_no": "QM001",
                     "scope": "Quality Management Systems", "valid_until": "11 Sep 2029"}
    assert rows[1]["valid_until"] == "1 Jan 2030"               # trailing note stripped
    assert all(r["name"] != "Hidden Body Ltd" for r in rows)    # NABCB commented this row out


def test_refresh_replaces_tables_removes_suspended_bodies_and_records_the_source(monkeypatch):
    monkeypatch.setattr(refresh_mod, "MIN_ROWS", {"nabcb": 2, "bis": 2})
    monkeypatch.setattr(nabcb, "fetch_bodies",
                        lambda: (nabcb.parse(NABCB_HTML), ["Suspended Certifiers LLP", "12 Jan 2026"]))
    monkeypatch.setattr(bis, "fetch_products", lambda: bis.parse(BIS_HTML))

    out = refresh_mod.refresh("all")
    assert out[0] == {"kind": "nabcb", "rows": 3, "removed_suspended": 1}
    assert out[1]["kind"] == "bis" and out[1]["rows"] == 5
    with connect() as c:
        names = {r["name"] for r in c.execute("SELECT name FROM nabcb_bodies").fetchall()}
    assert names == {"Alpha Certification Pvt Ltd", "Environmental Only Services"}
    meta = registry.get_meta()
    assert meta["nabcb"]["rows"] == 3 and meta["bis"]["source_url"].startswith("https://www.bis.gov.in")

    # a second refresh swaps the data instead of piling up
    refresh_mod.refresh("nabcb")
    assert registry.stats()["nabcb_bodies"] == 3


def test_one_source_failing_does_not_undo_the_other(monkeypatch):
    monkeypatch.setattr(refresh_mod, "MIN_ROWS", {"nabcb": 2, "bis": 2})
    monkeypatch.setattr(nabcb, "fetch_bodies", lambda: (nabcb.parse(NABCB_HTML), []))
    monkeypatch.setattr(bis, "fetch_products", lambda: (_ for _ in ()).throw(SourceError("BIS is slow")))
    out = refresh_mod.refresh("all")
    assert out[0]["kind"] == "nabcb" and out[0]["rows"] == 4
    assert out[1] == {"kind": "bis", "error": "BIS is slow"}
    assert registry.stats()["nabcb_bodies"] == 4

    with TestClient(app) as client:
        body = client.post("/admin/refresh/all").json()
        assert [r["kind"] for r in body["refreshed"]] == ["nabcb"]
        assert body["errors"] == [{"kind": "bis", "message": "BIS is slow"}]

    monkeypatch.setattr(nabcb, "fetch_bodies", lambda: (_ for _ in ()).throw(SourceError("NABCB is down")))
    with pytest.raises(SourceError, match="NABCB is down.*BIS is slow"):
        refresh_mod.refresh("all")


def test_a_page_that_suddenly_parses_to_almost_nothing_does_not_wipe_good_data(monkeypatch):
    registry.replace_nabcb([{"name": "Keep Me Ltd", "accreditation_no": "X1", "scope": "Quality Management Systems"}])
    monkeypatch.setattr(nabcb, "fetch_bodies", lambda: ([{"name": "Only One", "accreditation_no": "1"}], []))
    with pytest.raises(SourceError, match="nothing was changed"):
        refresh_mod.refresh_nabcb()
    assert registry.stats()["nabcb_bodies"] == 1
    assert registry.check_nabcb("Keep Me")["matched"]


def test_nabcb_check_knows_which_scheme_a_body_is_accredited_for(monkeypatch):
    monkeypatch.setattr(nabcb, "fetch_bodies", lambda: (nabcb.parse(NABCB_HTML), []))
    monkeypatch.setattr(refresh_mod, "MIN_ROWS", {"nabcb": 2, "bis": 2})
    refresh_mod.refresh_nabcb()
    qms = registry.check_nabcb("Alpha Certification", scheme_of("ISO 9001:2015"))
    assert qms["matched"] and qms["scheme_ok"] is True and qms["valid_until"] == "11 Sep 2029"
    env_only = registry.check_nabcb("Environmental Only Services", scheme_of("ISO 9001"))
    assert env_only["matched"] and env_only["scheme_ok"] is False
    assert scheme_of("ISO 14001:2015") == "environmental" and scheme_of("IATF 16949") is None


def test_a_csv_table_without_schemes_cannot_say_anything_about_the_scheme(tmp_path):
    p = tmp_path / "n.csv"
    p.write_text("name,accreditation_no\nPlain Certifiers,CB-1\n")
    registry.load_nabcb(p)
    assert registry.check_nabcb("Plain Certifiers", "quality management systems")["scheme_ok"] is None


def test_qco_match_needs_the_same_material_and_understands_tmt(monkeypatch):
    qco.replace_qco(bis.parse(BIS_HTML)[0])
    steel = qco.find_qco(["steel rods", "TMT bars", "rebar"])
    assert steel[0]["indian_standard"] == "IS 1786:2008"
    assert all("copper" not in m["product"].lower() for m in steel)
    copper = qco.find_qco(["copper rods"])
    assert {m["indian_standard"] for m in copper} == {"IS 613:2000", "IS 12444:2020"}
    assert qco.find_qco(["forged flanges"]) == []


def test_nabl_claims_become_a_manual_follow_up_because_nabl_has_no_public_list():
    from app.agents.certification import ensure_checked

    sid = upsert_supplier(SupplierExtraction(
        is_manufacturer=True, company_name="Lab Co",
        certifications=[CertClaim(standard="NABL accredited lab", number="TC-12345")]), "https://lab.test")
    ensure_checked(sid, iaf_enabled=False)
    cert = get_supplier(sid)["certifications"][0]
    assert cert["status"] == "unverifiable" and cert["method"] == "nabl_manual"
    assert "TC-12345" in cert["note"] and "nablwp.qci.org.in" in cert["note"]


def test_an_old_nabcb_table_is_rebuilt_so_a_body_keeps_every_scheme(tmp_path):
    with connect() as c:
        c.execute("DROP TABLE nabcb_bodies")
        c.execute("CREATE TABLE nabcb_bodies (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                  "name_norm TEXT NOT NULL, accreditation_no TEXT NOT NULL DEFAULT '', scope TEXT, "
                  "valid_until TEXT, UNIQUE (name_norm, accreditation_no))")
    init_db()
    rows = [{"name": "Shared Number Ltd", "accreditation_no": "N1", "scope": "Quality Management Systems"},
            {"name": "Shared Number Ltd", "accreditation_no": "N1", "scope": "Environmental Management Systems"}]
    assert registry.replace_nabcb(rows) == 2 and registry.stats()["nabcb_bodies"] == 2


def test_refresh_endpoint_reports_success_and_a_clear_error(monkeypatch):
    monkeypatch.setattr(refresh_mod, "MIN_ROWS", {"nabcb": 2, "bis": 2})
    monkeypatch.setattr(nabcb, "fetch_bodies", lambda: (nabcb.parse(NABCB_HTML), []))
    with TestClient(app) as client:
        ok = client.post("/admin/refresh/nabcb").json()
        assert ok["refreshed"][0]["rows"] == 4 and ok["tables"]["nabcb_bodies"] == 4
        assert client.get("/health").json()["meta"]["nabcb"]["rows"] == 4

        monkeypatch.setattr(nabcb, "fetch_bodies", lambda: (_ for _ in ()).throw(SourceError("site is down")))
        bad = client.post("/admin/refresh/nabcb")
        assert bad.status_code == 502 and "site is down" in bad.json()["detail"]
        assert client.post("/admin/refresh/nope").status_code == 502
