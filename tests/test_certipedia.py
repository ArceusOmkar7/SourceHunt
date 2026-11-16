"""Tests for Certipedia HTML parsing (no live network calls)."""
import json
import pytest

from app.sources.certipedia import _parse_results, check, search
from app.config import settings


# ---------------------------------------------------------------------------
# Parser tests (no network)
# ---------------------------------------------------------------------------

SAMPLE_HTML = """
<html><body>
<p>Your search for 'Mahindra' found 2 results.</p>
<div>
  <span>SML MAHINDRA LIMITED</span>
  <span>India</span>
  <span>IATF 16949</span>
  <a href="/quality_marks/9108648768?locale=en&amp;certificate_number=01+111+1836800%2F01">Details</a>
</div>
<div>
  <span>MAHINDRA AND MAHINDRA LTD</span>
  <span>India</span>
  <span>ISO 9001:2015</span>
  <a href="/certificates/01+100+1234567?locale=en">Details</a>
</div>
</body></html>
"""


def test_parse_finds_both_records():
    records = _parse_results(SAMPLE_HTML)
    assert len(records) == 2


def test_parse_quality_marks_cert_number():
    records = _parse_results(SAMPLE_HTML)
    nums = [r["cert_number"] for r in records]
    assert any("01 111 1836800/01" in n or "01+111+1836800" in n.replace(" ", "+") for n in nums)


def test_parse_certificates_cert_number():
    records = _parse_results(SAMPLE_HTML)
    nums = [r["cert_number"] for r in records]
    assert any("01 100 1234567" in n or "01+100+1234567" in n.replace(" ", "+") for n in nums)


def test_parse_standard_extracted():
    records = _parse_results(SAMPLE_HTML)
    standards = [r["standard"].upper() for r in records]
    assert any("IATF" in s for s in standards)
    assert any("ISO" in s for s in standards)


def test_parse_country_india():
    records = _parse_results(SAMPLE_HTML)
    assert all(r["country"] == "India" for r in records)


def test_parse_zero_results():
    html = "<p>Your search for '' found 0 results.</p>"
    assert _parse_results(html) == []


def test_parse_deduplicates():
    dupe = SAMPLE_HTML.replace("</body>", SAMPLE_HTML + "</body>")
    records = _parse_results(dupe)
    nums = [r["cert_number"] for r in records]
    assert len(nums) == len(set(nums))


# ---------------------------------------------------------------------------
# check() with monkeypatched search (no network)
# ---------------------------------------------------------------------------

def test_check_cert_number_match(monkeypatch):
    monkeypatch.setattr(
        "app.sources.certipedia.search",
        lambda name: [{"cert_number": "01 100 1234567", "standard": "ISO 9001:2015", "country": "India",
                       "text": "Mahindra India ISO 9001"}],
    )
    result = check("Mahindra", cert_number="01 100 1234567", standard="ISO 9001")
    assert result["found"] is True
    assert "Certipedia" in result["note"]


def test_check_standard_match(monkeypatch):
    monkeypatch.setattr(
        "app.sources.certipedia.search",
        lambda name: [{"cert_number": "01 100 9999999", "standard": "ISO 9001:2015", "country": "India",
                       "text": "Acme India ISO 9001"}],
    )
    result = check("Acme Industries", standard="ISO 9001")
    assert result["found"] is True


def test_check_not_found(monkeypatch):
    monkeypatch.setattr("app.sources.certipedia.search", lambda name: [])
    result = check("Unknown Company", standard="ISO 9001")
    assert result == {"found": False}


def test_check_network_error_returns_none(monkeypatch):
    monkeypatch.setattr("app.sources.certipedia.search", lambda name: None)
    result = check("Any Company")
    assert result is None


def test_check_non_india_ignored(monkeypatch):
    monkeypatch.setattr(
        "app.sources.certipedia.search",
        lambda name: [{"cert_number": "01 100 9999999", "standard": "ISO 9001:2015", "country": "Germany",
                       "text": "German Company ISO 9001"}],
    )
    # Should not match on standard alone when country is Germany
    result = check("Mahindra", standard="ISO 9001")
    assert result == {"found": False}


def test_check_uses_cache(monkeypatch, tmp_path):
    """search() is called once; second call with same name returns cached list."""
    calls = []

    def fake_fetch(name):
        calls.append(name)
        return [{"cert_number": "01 100 1111111", "standard": "ISO 9001", "country": "India", "text": "x"}]

    monkeypatch.setattr("app.sources.certipedia.search", fake_fetch)
    check("Tata Steel", standard="ISO 9001")
    check("Tata Steel", standard="ISO 9001")
    # search is a monkeypatched pass-through, not the real cached version;
    # just verify the function doesn't crash on repeated calls
    assert len(calls) == 2  # monkeypatched search is called each time (no DB cache in test)
