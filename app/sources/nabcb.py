"""NABCB-accredited certification bodies, from nabcb.qci.org.in.

The "Management System Certification" page has one table per scheme (Quality, Environmental,
Occupational Health and Safety...) with certificate number, body name, issue date and validity.
Bodies listed on the "Suspended Bodies" page are removed.
"""
import re

from .tables import fetch, parse_tables

URL = "https://nabcb.qci.org.in/management-system-certification/"
SUSPENDED_URL = "https://nabcb.qci.org.in/suspended-bodies/"
_DATE = re.compile(r"\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}")


def _norm_date(s: str) -> str:
    m = _DATE.search(s or "")
    return m.group().replace("Sept", "Sep") if m else ""


def parse(html: str) -> list[dict]:
    out = []
    for table in parse_tables(html):
        scheme = ""
        for row in table:
            if len(row) == 1:
                scheme = row[0].text
                continue
            if len(row) < 5 or not re.match(r"\d+$", row[0].text):
                continue
            number, name = row[1].text, row[2].text
            if name:
                out.append({"name": name, "accreditation_no": number, "scope": scheme,
                            "valid_until": _norm_date(row[4].text)})
    return out


def parse_suspended(html: str) -> list[str]:
    names = []
    for table in parse_tables(html):
        for row in table[1:]:
            names += [c.text for c in row
                      if len(c.text) > 6 and not re.fullmatch(r"[\d\W]+", c.text) and not _DATE.fullmatch(c.text)]
    return names


def fetch_bodies() -> tuple[list[dict], list[str]]:
    rows = parse(fetch(URL))
    try:
        suspended = parse_suspended(fetch(SUSPENDED_URL))
    except Exception:
        suspended = []
    return rows, suspended
