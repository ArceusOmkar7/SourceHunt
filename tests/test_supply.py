from app.exa_client import parse_search
from app.marketplace import marketplace_leads
from app.models import OrderRequest, SupplierExtraction
from app.ranking import rank_run
from app.results import build_results
from app.runs import create_run, save_meta
from app.store import link_run, upsert_supplier
from app.supply import company_supply


def test_listing_figures_keep_units_and_ignore_competing_products(monkeypatch):
    hits = parse_search("""Title: Copper Winding Wire | Example Metals
URL: https://www.tradeindia.com/products/copper-winding-wire-1234567.html
Highlights:
| Minimum Order Quantity | 200 Kilograms |
| Supply Ability | 550 Per Week |
| Delivery Time | 1 Week |
### Compare With Similar Products
Minimum order quantity: 5 pieces
Supply Ability 10000 Piece Per Month
""")
    monkeypatch.setattr("app.marketplace.search", lambda *args, **kwargs: hits)
    order = OrderRequest(product="copper winding wire", city="Ahmedabad")
    leads = marketplace_leads(order)
    run_id = create_run("copper winding wire in Ahmedabad", order.model_dump())
    save_meta(run_id, marketplace_leads=leads)
    for name, domain in [("Example Metals Pvt Ltd", "example.test"), ("Other Metals", "other.test")]:
        link_run(run_id, upsert_supplier(SupplierExtraction(is_manufacturer=True, company_name=name,
            city="Ahmedabad", products=[order.product]), f"https://{domain}"))
    rank_run(run_id, order, [])
    suppliers = {s["name"]: s["supply_figures"] for s in build_results(run_id)["suppliers"]}
    matched = suppliers["Example Metals Pvt Ltd"]
    assert {f["value"] for f in matched} == {"200 Kilograms", "550 Per Week (unit not stated)", "1 Week"}
    assert all(f["url"] == hits[0]["url"] for f in matched)
    assert suppliers["Other Metals"] == []
    assert not any(s.get("supply_figures") for lead in marketplace_leads(
        order.model_copy(update={"product": "cotton gloves"})) for s in lead["sources"])


def test_company_site_figures_keep_original_page_links():
    website = "https://example.test/"
    result = company_supply("Example Metals\n--- https://example.test/factory ---\n"
                            "Production capacity: 500 tonnes per year", website)
    assert result == [{"field": "capacity", "value": "500 tonnes per year",
                       "url": "https://example.test/factory", "source": "Company website"}]
