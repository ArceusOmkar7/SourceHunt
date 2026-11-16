"""Saved NABCB (accredited certification bodies) and NABL (accredited labs) tables.

Neither body offers a public API, so the lists are loaded from CSV and checked locally.
An empty table means "not checked", never "not accredited".
"""
import csv
from datetime import date, datetime
from pathlib import Path

from .db import connect, now
from .text import norm_name, norm_number, similarity

MATCH_THRESHOLD = 0.85
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%b %Y")


def parse_date(s: str | None) -> date | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime((s or "").strip(), fmt).date()
        except ValueError:
            continue
    return None


def is_expired(valid_until: str | None) -> bool | None:
    d = parse_date(valid_until)
    return None if d is None else d < date.today()


def read_rows(path: str | Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return [
            {(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in row.items()}
            for row in reader
        ]


def pick(row: dict, *keys: str) -> str | None:
    for k in keys:
        if row.get(k):
            return row[k]
    return None


def load_nabcb(path: str | Path) -> int:
    n = 0
    with connect() as c:
        for r in read_rows(path):
            name = pick(r, "name", "body_name", "certification_body", "cab_name")
            if not name:
                continue
            cur = c.execute(
                "INSERT OR REPLACE INTO nabcb_bodies (name, name_norm, accreditation_no, scope, valid_until) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, norm_name(name), pick(r, "accreditation_no", "accreditation_number", "acc_no") or "",
                 pick(r, "scope"), pick(r, "valid_until", "valid_upto", "validity", "expiry")),
            )
            n += cur.rowcount
    return n


def load_nabl(path: str | Path) -> int:
    n = 0
    with connect() as c:
        for r in read_rows(path):
            name = pick(r, "name", "lab_name", "laboratory", "laboratory_name")
            if not name:
                continue
            cur = c.execute(
                "INSERT OR REPLACE INTO nabl_labs (name, name_norm, certificate_no, city, state, scope, valid_until) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (name, norm_name(name), pick(r, "certificate_no", "certificate_number", "cert_no") or "",
                 pick(r, "city"), pick(r, "state"), pick(r, "scope"),
                 pick(r, "valid_until", "valid_upto", "validity", "expiry")),
            )
            n += cur.rowcount
    return n


def _best(rows, query: str) -> tuple[dict | None, float]:
    best, score = None, 0.0
    for r in rows:
        s = similarity(query, r["name"])
        if s > score:
            best, score = r, s
    return best, score


def check_nabcb(issuer: str, scheme: str | None = None) -> dict:
    """Is this body NABCB-accredited, and for the scheme the certificate is under?

    `scheme` is the start of a NABCB table heading (see certs.scheme_of). A body accredited for
    environmental certification only has not been accredited to issue ISO 9001 certificates.
    """
    with connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM nabcb_bodies").fetchall()]
    if not rows:
        return {"checked": False, "reason": "NABCB table is empty; load it first"}
    scored = sorted(((similarity(issuer, r["name"]), r) for r in rows), key=lambda x: -x[0])
    best_score, best = scored[0]
    if best_score < MATCH_THRESHOLD:
        return {"checked": True, "matched": False, "score": round(best_score, 2), "best_guess": best["name"]}
    # every table row of the best-matching body (a body appears once per scheme it is accredited for)
    body = [r for s, r in scored if s >= best_score - 0.02]
    in_scheme = [r for r in body if scheme and (r["scope"] or "").lower().startswith(scheme)]
    chosen = (in_scheme or body)[0]
    knows_schemes = any(r["scope"] for r in body)  # a CSV without a scheme column cannot tell
    return {"checked": True, "matched": True, "name": chosen["name"], "score": round(best_score, 2),
            "accreditation_no": chosen["accreditation_no"], "valid_until": chosen["valid_until"],
            "expired": is_expired(chosen["valid_until"]),
            "scheme_ok": (bool(in_scheme) if knows_schemes else None) if scheme else None,
            "schemes": sorted({r["scope"] for r in body if r["scope"]})}


def replace_nabcb(rows: list[dict]) -> int:
    """Swap the whole table for a fresh copy of the official list (so withdrawn bodies disappear)."""
    with connect() as c:
        c.execute("DELETE FROM nabcb_bodies")
        for r in rows:
            c.execute("INSERT OR REPLACE INTO nabcb_bodies (name, name_norm, accreditation_no, scope, valid_until) "
                      "VALUES (?, ?, ?, ?, ?)",
                      (r["name"], norm_name(r["name"]), r.get("accreditation_no") or "", r.get("scope"),
                       r.get("valid_until")))
    return len(rows)


def record_meta(kind: str, source_url: str, rows: int, note: str = "") -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO reference_meta (kind, source_url, fetched_at, rows, note) "
                  "VALUES (?, ?, ?, ?, ?)", (kind, source_url, now(), rows, note))


def get_meta() -> dict:
    with connect() as c:
        return {r["kind"]: dict(r) for r in c.execute("SELECT * FROM reference_meta").fetchall()}


def check_nabl(name: str, number: str | None = None) -> dict:
    with connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM nabl_labs").fetchall()]
    if not rows:
        return {"checked": False, "reason": "NABL table is empty; load it first"}
    best, score = None, 0.0
    if number:
        want = norm_number(number)
        for r in rows:
            if r["certificate_no"] and norm_number(r["certificate_no"]) == want:
                best, score = r, 1.0
                break
    if best is None:
        best, score = _best(rows, name)
    if best and score >= MATCH_THRESHOLD:
        return {"checked": True, "matched": True, "name": best["name"], "score": round(score, 2),
                "certificate_no": best["certificate_no"], "valid_until": best["valid_until"],
                "expired": is_expired(best["valid_until"])}
    return {"checked": True, "matched": False, "score": round(score, 2),
            "best_guess": best["name"] if best else None}


def stats() -> dict:
    tables = ("nabcb_bodies", "nabl_labs", "qco_products", "leads", "suppliers", "certifications")
    with connect() as c:
        return {t: c.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"] for t in tables}
