import httpx

from app.config import settings
from app.iaf import IAFClient


def _client(monkeypatch, handler):
    monkeypatch.setattr(settings, "iaf_api_url", "https://iaf.test")
    monkeypatch.setattr(settings, "iaf_api_key", "secret")
    return IAFClient(transport=httpx.MockTransport(handler))


def _exact(request):
    return httpx.Response(200, json={"match_type": "exactly_matched",
                                     "certificates": [{"certificate_number": "QMS-12345"}]})


def test_not_configured():
    assert IAFClient().verify("Acme").status == "not_configured"


def test_exact_match_confirms_number_and_costs_one_credit(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.headers["x-http-authorization"])
        return _exact(request)

    c = _client(monkeypatch, handler)
    res = c.verify("Acme Steels Pvt Ltd", ["QMS 12345"])
    assert res.status == "verified" and res.numbers_confirmed == ["QMS 12345"]
    assert seen == ["secret"]
    assert c.budget_left() == (settings.iaf_credits_per_month - 1, settings.iaf_credits_per_year - 1)


def test_second_lookup_is_cached_and_free(monkeypatch):
    calls = []
    c = _client(monkeypatch, lambda r: (calls.append(1), _exact(r))[1])
    c.verify("Acme Steels", ["QMS-12345"])
    again = c.verify("ACME STEELS PVT LTD", ["QMS-12345"])
    assert again.cached and len(calls) == 1
    assert c.budget_left()[0] == settings.iaf_credits_per_month - 1


def test_number_not_in_record_is_not_verified(monkeypatch):
    c = _client(monkeypatch, _exact)
    assert c.verify("Acme", ["XYZ-00000"]).status == "company_found"


def test_not_found_is_free(monkeypatch):
    c = _client(monkeypatch, lambda r: httpx.Response(404, json={"title": "Not Found"}))
    assert c.verify("Nobody Ltd", ["A-12345"]).status == "not_found"
    assert c.budget_left()[0] == settings.iaf_credits_per_month


def test_budget_guard_blocks_the_call(monkeypatch):
    calls = []
    c = _client(monkeypatch, lambda r: (calls.append(1), _exact(r))[1])
    monkeypatch.setattr(settings, "iaf_credits_per_month", 0)
    assert c.verify("Acme").status == "budget_exhausted" and not calls


def test_bad_key_is_an_error_not_a_crash(monkeypatch):
    c = _client(monkeypatch, lambda r: httpx.Response(401, json={"title": "Unauthorized"}))
    assert c.verify("Acme").status == "error"
