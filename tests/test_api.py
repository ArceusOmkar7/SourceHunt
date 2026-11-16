from fastapi.testclient import TestClient

from app.main import app


def test_chat_asks_for_missing_city_then_starts_a_run():
    with TestClient(app) as client:
        first = client.post("/chat", json={"message": "I need steel rods"}).json()
        assert first["type"] == "clarify" and "city" in first["question"].lower()

        second = client.post("/chat", json={"message": "Vadodara", "history": ["I need steel rods in"]}).json()
        assert second["type"] == "started" and second["order"]["city"] == "Vadodara"

        status = client.get(second["status_url"]).json()
        assert status["status"] in {"queued", "running", "done"}
        assert client.get(second["results_url"]).status_code == 200


def test_admin_load_and_health():
    with TestClient(app) as client:
        csv = b"name,accreditation_no\nTest Certifiers,CB-1\n"
        r = client.post("/admin/load/nabcb", files={"file": ("n.csv", csv, "text/csv")})
        assert r.json()["rows_loaded"] == 1
        assert client.post("/admin/load/nope", files={"file": ("n.csv", csv)}).status_code == 404
        h = client.get("/health").json()
        assert h["tables"]["nabcb_bodies"] == 1 and h["exa_configured"] is False


def test_runs_list_and_ui_are_served():
    with TestClient(app) as client:
        assert client.get("/runs").json() == []
        client.post("/runs", json={"order_text": "steel rods in Vadodara"})
        listed = client.get("/runs").json()
        assert len(listed) == 1 and listed[0]["order_text"] == "steel rods in Vadodara"

        page = client.get("/")
        assert page.status_code == 200 and "Supplier Search" in page.text
        assert client.get("/app.js").status_code == 200 and client.get("/styles.css").status_code == 200
        assert client.get("/styles.css").headers["cache-control"] == "no-cache"
        assert client.get("/health").json()["tables"]  # the static mount must not shadow the API


def test_searches_that_stopped_reporting_are_marked_failed_on_startup():
    from app.db import connect, log_event
    from app.runs import create_run, fail_stale_runs, get_run, set_status

    stale, active, finished = create_run("a in b"), create_run("c in d"), create_run("e in f")
    for rid in (stale, active):
        set_status(rid, "running")
        log_event(rid, "discovery", "working")
    set_status(finished, "done")
    with connect() as c:  # the stale run last reported 40 minutes ago
        c.execute("UPDATE run_events SET ts='2020-01-01T00:00:00+00:00' WHERE run_id=?", (stale,))

    assert fail_stale_runs(15) == 1
    assert get_run(stale)["status"] == "failed" and "interrupted" in get_run(stale)["error"]
    assert get_run(active)["status"] == "running" and get_run(finished)["status"] == "done"


def test_unknown_run_is_404():
    with TestClient(app) as client:
        assert client.get("/runs/999").status_code == 404
