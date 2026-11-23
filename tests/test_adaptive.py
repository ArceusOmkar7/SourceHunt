from fastapi.testclient import TestClient

from app.agents import adaptive, discovery
from app.config import settings
from app.main import app
from app.models import OrderRequest, ProductNames, SupplierExtraction
from app.results import build_results
from app.runs import create_run, get_run, load_meta, set_status
from app.store import link_run, run_supplier_ids, upsert_supplier

ORDER = OrderRequest(product="steel rods", product_terms=["TMT bars"], city="Vadodara", state="Gujarat")


def seed(run, name, city="Vadodara", products=None):
    sid = upsert_supplier(SupplierExtraction(is_manufacturer=True, company_name=name, city=city,
        state="Gujarat", products=products if products is not None else ["steel rods"]), f"https://{name}.test")
    link_run(run, sid)
    return sid


def new_run():
    return create_run("steel rods in Vadodara", ORDER.model_dump())


def test_strong_shortlist_does_not_search_or_generate_terms(monkeypatch):
    run = new_run()
    for name in ("one", "two", "three"): seed(run, name)
    monkeypatch.setattr(adaptive, "alternative_terms", lambda order: (_ for _ in ()).throw(AssertionError("No recovery needed")))
    report = adaptive.run_adaptive(run, ORDER)
    assert report["outcome"] == "sufficient" and not report["attempts"]
    assert report["expansion_offer"] is None


def test_recovers_even_when_initial_candidate_limit_was_filled_by_wrong_city(monkeypatch):
    run = new_run()
    for i in range(settings.max_suppliers_per_run): seed(run, f"outside{i}", city="Surat")
    hits = [{"url":f"https://new{i}.test", "title":"", "snippet":""} for i in range(3)]
    queries = []
    monkeypatch.setattr(discovery, "_search_raw", lambda query: (queries.append(query) or hits))
    monkeypatch.setattr(discovery, "read_page", lambda url: url)
    monkeypatch.setattr(discovery, "extract_supplier", lambda text,url: SupplierExtraction(
        is_manufacturer=True, company_name=url, city="Vadodara", state="Gujarat", products=["TMT bars"]))
    report = adaptive.run_adaptive(run, ORDER)
    assert report["outcome"] == "recovered" and report["after"]["relevant"] == 3
    assert len(queries) == 1 and "Vadodara" in queries[0] and "Gujarat" in queries[0]
    assert len(run_supplier_ids(run)) == settings.max_suppliers_per_run + 3
    assert report["expansion_offer"] is None
    assert load_meta(run)["order"]["location_mode"] == "strict"


def test_results_cap_ranked_suppliers_and_count_location_exclusions_separately(monkeypatch):
    from app.ranking import rank_run

    monkeypatch.setattr(settings, "max_suppliers_per_run", 10)
    run = new_run()
    for i in range(12):
        seed(run, f"local{i}")
    seed(run, "outside", city="Surat")
    rank_run(run, ORDER, [])

    results = build_results(run)
    assert [supplier["rank"] for supplier in results["suppliers"]] == list(range(1, 11))
    assert results["excluded_by_location"] == 1


def test_weak_product_matches_trigger_recovery_not_just_raw_count(monkeypatch):
    run = new_run()
    for name in ("one", "two", "three"): seed(run, name, products=["leather handbags"])
    monkeypatch.setattr(settings, "adaptive_max_queries", 2)
    queries = []
    monkeypatch.setattr(discovery, "_search_raw", lambda query: (queries.append(query) or []))
    report = adaptive.run_adaptive(run, ORDER)
    assert len(queries) == 2 and report["attempts"][0]["reason"] == "weak_product_match"
    assert report["expansion_offer"]["status"] == "pending"
    assert load_meta(run)["order"]["location_mode"] == "strict"


def test_duplicate_domains_and_errors_consume_bounded_attempts(monkeypatch):
    run = new_run()
    monkeypatch.setattr(settings, "adaptive_max_queries", 3)
    monkeypatch.setattr(settings, "adaptive_max_pages", 2)
    hits = [{"url":"https://bad.test/a"}, {"url":"https://bad.test/b"}, {"url":"https://other.test"}]
    monkeypatch.setattr(discovery, "_search_raw", lambda query: hits)
    reads=[]
    monkeypatch.setattr(discovery, "read_page", lambda url: (reads.append(url), "")[1])
    report = adaptive.run_adaptive(run, ORDER)
    assert len(reads) == 2 and report["pages_read"] == 2
    assert len(report["attempts"]) == 1  # Page budget, not repeated domains, ends this run.


def test_query_failure_is_not_permission_to_expand(monkeypatch):
    run = new_run()
    def fail(query): raise RuntimeError("offline")
    monkeypatch.setattr(discovery, "_search_raw", fail)
    report = adaptive.run_adaptive(run, ORDER)
    assert len(report["attempts"]) == settings.adaptive_max_queries
    assert report["outcome"] == "unavailable" and report["location_changed"] is False
    assert report["expansion_offer"] is None
    assert load_meta(run)["order"]["city"] == "Vadodara"
    assert get_run(run)["status"] == "queued"  # No wider run is started here.


def test_generated_synonyms_are_available_to_later_ranking(monkeypatch):
    run = new_run()
    monkeypatch.setattr(settings, "use_agents", True)
    monkeypatch.setattr(adaptive, "structured", lambda *a: ProductNames(names=["reinforcing bars"]))
    monkeypatch.setattr(discovery, "_search_raw", lambda q: [])
    adaptive.run_adaptive(run, ORDER)
    updated = load_meta(run)["order"]
    assert "reinforcing bars" in updated["product_terms"]
    assert updated["product"] == ORDER.product and updated["city"] == ORDER.city


def test_expansion_requires_explicit_choice_and_approved_child_preserves_constraints(monkeypatch):
    run = new_run()
    monkeypatch.setattr(discovery, "_search_raw", lambda q: [])
    adaptive.run_adaptive(run, ORDER)
    set_status(run, "done")
    started=[]
    monkeypatch.setattr("app.main.run_pipeline", lambda child: started.append(child))
    with TestClient(app) as client:
        assert client.post(f"/runs/{run}/location-decision",json={}).status_code == 422
        approved=client.post(f"/runs/{run}/location-decision",json={"approved":True})
        assert approved.status_code == 200
        child=approved.json()["run_id"]
        assert child != run and started == [child]
        assert client.post(f"/runs/{run}/location-decision",json={"approved":True}).json()["run_id"] == child
        assert started == [child]
    assert load_meta(run)["order"]["location_mode"] == "strict"
    child_order=load_meta(child)["order"]
    assert child_order == {**load_meta(run)["order"], "location_mode":"rank"}
    assert load_meta(child)["location_expansion"]["parent_run_id"] == run


def test_declining_expansion_keeps_original_area_and_starts_nothing(monkeypatch):
    run = new_run()
    monkeypatch.setattr(discovery, "_search_raw", lambda q: [])
    adaptive.run_adaptive(run, ORDER)
    set_status(run, "done")
    monkeypatch.setattr("app.main.run_pipeline", lambda child: (_ for _ in ()).throw(AssertionError("No approval")))
    with TestClient(app) as client:
        assert client.post(f"/runs/{run}/location-decision",json={"approved":False}).status_code == 200
        assert client.post(f"/runs/{run}/location-decision",json={"approved":True}).status_code == 409
    assert load_meta(run)["order"]["location_mode"] == "strict"
    assert build_results(run)["adaptive_search"]["expansion_offer"]["status"] == "declined"


def test_no_offer_or_unfinished_run_cannot_be_expanded():
    run = new_run()
    with TestClient(app) as client:
        assert client.post(f"/runs/{run}/location-decision",json={"approved":True}).status_code == 409
        set_status(run,"done")
        assert client.post(f"/runs/{run}/location-decision",json={"approved":True}).status_code == 409
        assert client.post("/runs/999/location-decision",json={"approved":True}).status_code == 404


def test_material_alone_does_not_make_a_weak_product_match_sufficient():
    run = new_run()
    for name in ("one", "two", "three"): seed(run, name, products=["stainless steel sheets"])
    order=ORDER.model_copy(update={"material":"stainless steel", "product":"leather gloves", "product_terms":[]})
    assert adaptive.assess(run,order)["relevant"] == 0


def test_broader_query_is_used_only_after_order_explicitly_permits_it(monkeypatch):
    run = new_run()
    queries=[]
    monkeypatch.setattr(discovery,"_search_raw",lambda q: (queries.append(q) or []))
    discovery.fallback_discovery(run,ORDER)
    assert queries and all("Vadodara" in q for q in queries)
    queries.clear()
    discovery.fallback_discovery(run,ORDER.model_copy(update={"location_mode":"rank"}))
    assert queries and all("India" in q and "Vadodara" not in q for q in queries)
