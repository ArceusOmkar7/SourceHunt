import pytest

from app import exa_client
from app.config import settings
from app.exa_client import ExaUnavailable, is_blocked, parse_fetch, parse_search, read_page, search

SEARCH_TEXT = """Title: Stallion TMT
URL: https://stalliontmt.com/
Published: N/A
Author: N/A
Highlights:
RRR Steel Rolling Mills Pvt Ltd is located at village Paladi, taluka Waghodia in Vadodara District.

...

## Stallion Tmt Is The New Generation High Strength Ribbed Reinforcement Bars.

---

Title: Steel suppliers
URL: https://www.indiamart.com/baroda-steel/,
Published: N/A
Author: N/A
Highlights:
Marketplace listing.
"""

FETCH_TEXT = """# Stallion TMT
URL: https://stalliontmt.com/

Stallion TMT is made in Waghodia, Vadodara.

# Quality Assurance - Stallion TMT
URL: https://stalliontmt.com/quality

Tested as per IS:1786:2008 on a 100 ton UTM.

Error fetching https://stalliontmt.com/about-us: CRAWL_NOT_FOUND
Error fetching https://stalliontmt.com/certifications: CRAWL_NOT_FOUND
"""


def test_parse_search_extracts_title_url_snippet():
    hits = parse_search(SEARCH_TEXT)
    assert [h["title"] for h in hits] == ["Stallion TMT", "Steel suppliers"]
    assert hits[0]["url"] == "https://stalliontmt.com/" and "Waghodia" in hits[0]["snippet"]
    assert hits[1]["url"] == "https://www.indiamart.com/baroda-steel/"  # trailing comma stripped
    assert is_blocked(hits[1]["url"]) and not is_blocked(hits[0]["url"])


def test_parse_fetch_drops_failed_pages():
    pages = parse_fetch(FETCH_TEXT)
    assert [u for u, _ in pages] == ["https://stalliontmt.com/", "https://stalliontmt.com/quality"]
    assert all("Error fetching" not in body for _, body in pages)


def test_read_page_batches_subpages_and_caches(monkeypatch):
    calls = []

    def fake(name, args, attempts=2):
        calls.append((name, args))
        return FETCH_TEXT

    monkeypatch.setattr(exa_client, "_call_tool", fake)
    text = read_page("https://stalliontmt.com/")
    assert text.startswith("Stallion TMT") and "--- https://stalliontmt.com/quality ---" in text
    name, args = calls[0]
    assert name == "web_fetch_exa" and args["urls"][0] == "https://stalliontmt.com/"
    assert "https://stalliontmt.com/certifications" in args["urls"]
    assert read_page("https://stalliontmt.com/") == text and len(calls) == 1  # second read is cached


def test_search_sends_objective_and_count(monkeypatch):
    seen = {}
    monkeypatch.setattr(exa_client, "_call_tool", lambda name, args, attempts=2: seen.update(args=args, name=name) or SEARCH_TEXT)
    assert len(search("tmt bars vadodara", num_results=5)) == 2
    assert seen["name"] == "web_search_exa" and seen["args"]["numResults"] == 5
    assert "tmt bars vadodara" in seen["args"]["objective"]


def test_empty_url_disables_search():
    assert settings.exa_mcp_url == ""
    with pytest.raises(ExaUnavailable):
        search("anything")
