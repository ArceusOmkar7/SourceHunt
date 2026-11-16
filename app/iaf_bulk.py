"""IAF CertSearch without the API: bulk matching through IAF's own "Import Company Data" feature.

1. `export_companies(run_id)` writes the run's suppliers as a CSV to paste into IAF's Excel template.
2. IAF matches them against its database; its Companies list can be exported (CSV, JSON, JSONL, XML).
3. `apply_export(text)` reads that export and records what it proves.

The export's column names are not documented, so headers are matched loosely (see FIELDS) and the
first real file may need one more alias. Nothing is marked verified from a company name alone.
"""
import csv
import io
import json
import re
from datetime import datetime

from .certs import kind_of, scheme_of
from .db import connect, now
from .store import get_supplier, update_cert
from .text import norm_number, similarity

EXPORT_COLUMNS = ["Company Name", "Country", "City", "Website", "Reference"]
METHOD = "iaf_bulk"
SOURCE = "IAF CertSearch export"

FIELDS = {
    "company": ("companyname", "company", "legalname", "entityname", "certifiedentity", "name"),
    "match": ("matchstatus", "matchingstatus", "matchtype", "matchresult", "match"),
    "standard": ("standard", "certificationstandard", "certificatestandard", "standardscheme",
                 "certificationscheme", "scheme"),
    "number": ("certificatenumber", "certificateno", "certificatenum", "certno", "certnumber",
               "certificateid"),
    "issuer": ("certificationbody", "certbody", "issuingbody", "issuedby", "issuer", "cb"),
    "expiry": ("expirydate", "expirationdate", "validuntil", "validto", "enddate", "expiry"),
    "cstatus": ("certificatestatus", "certstatus", "status"),
    "reference": ("reference", "companyidnumber", "companyid", "externalid"),
}
_BAD_STATUS = re.compile(r"suspend|withdraw|cancel|expire|invalid|inactive|revok|lapse", re.I)
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%Y/%m/%d")


def _safe_cell(v: str) -> str:
    """Names come from the web; stop a spreadsheet from running one that starts like a formula."""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def export_companies(run_id: int | None = None) -> str:
    """One run's suppliers, or every saved supplier (run_id None) so one IAF trial can check them all."""
    with connect() as c:
        if run_id is None:
            rows = c.execute("SELECT id, name, city, website FROM suppliers ORDER BY id").fetchall()
        else:
            rows = c.execute(
                "SELECT s.id, s.name, s.city, s.website FROM run_suppliers rs "
                "JOIN suppliers s ON s.id = rs.supplier_id WHERE rs.run_id=? ORDER BY rs.rowid", (run_id,)
            ).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(EXPORT_COLUMNS)
    for r in rows:
        w.writerow([_safe_cell(r["name"]), "India", _safe_cell(r["city"] or ""),
                    _safe_cell(r["website"] or ""), r["id"]])
    return buf.getvalue()


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _flat(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(_flat(v, prefix + k))
        elif not isinstance(v, list):
            out[prefix + k] = v
    return out


def _expand(d: dict) -> list[dict]:
    """One record per certificate when the JSON nests certificates under a company."""
    base = _flat(d)
    kids = [x for v in d.values() if isinstance(v, list) for x in v if isinstance(x, dict)]
    return [{**base, **_flat(k)} for k in kids] or [base]


def _records(text: str) -> list[dict]:
    t = text.lstrip("﻿").strip()
    if not t:
        return []
    if t[0] in "[{":
        try:
            data = json.loads(t)
        except ValueError:
            data = [json.loads(line) for line in t.splitlines() if line.strip()]
        if isinstance(data, dict):
            data = next((data[k] for k in ("data", "results", "companies") if isinstance(data.get(k), list)),
                        [data])
        return [r for d in data if isinstance(d, dict) for r in _expand(d)]
    try:
        dialect = csv.Sniffer().sniff(t[:2000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return list(csv.DictReader(io.StringIO(t), dialect=dialect))


def normalise(rec: dict) -> dict | None:
    keys = {_key(str(k)): ("" if v is None else str(v).strip()) for k, v in rec.items() if k}
    out = {f: next((keys[n] for n in names if keys.get(n)), "") for f, names in FIELDS.items()}
    return out if out["company"] else None


def _match_state(value: str) -> str:
    v = value.lower()
    if not v:
        return "unknown"
    if "not" in v or "unmatch" in v or "no match" in v or v in ("none", "no"):
        return "none"
    if "loose" in v:
        return "loose"
    return "exact" if "exact" in v or "match" in v else "unknown"


def _expired(expiry: str) -> bool:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(expiry[:11].strip(), fmt) < datetime.now()
        except ValueError:
            continue
    return False


def _find_supplier(rec: dict, suppliers: list[dict]) -> dict | None:
    if rec["reference"].isdigit():
        for s in suppliers:
            if s["id"] == int(rec["reference"]) and similarity(rec["company"], s["name"]) >= 0.6:
                return s
    best = max(suppliers, key=lambda s: similarity(rec["company"], s["name"]), default=None)
    return best if best and similarity(rec["company"], best["name"]) >= 0.92 else None


def _record_certificate(c, sup: dict, rec: dict, summary: dict) -> None:
    number = rec["number"]
    standard = rec["standard"] or "ISO management system certificate"
    bad = _BAD_STATUS.search(rec["cstatus"]) or (rec["expiry"] and _expired(rec["expiry"]))
    status = "mismatch" if bad else "verified"
    why = (f"IAF CertSearch lists {standard} {number} issued by {rec['issuer'] or 'an accredited body'}"
           + (f", valid until {rec['expiry']}" if rec["expiry"] else "")
           + (f", status {rec['cstatus']}" if rec["cstatus"] else "")
           + ("; the certificate is not currently valid" if bad else "") + ".")
    certs = c.execute("SELECT * FROM certifications WHERE supplier_id=?", (sup["id"],)).fetchall()
    target = next((x for x in certs if norm_number(x["number"]) == norm_number(number)), None)
    if not target:
        scheme = scheme_of(standard)
        target = next((x for x in certs if not x["number"] and x["status"] == "claimed"
                       and kind_of(x["standard"]) == "iso"
                       and (scheme_of(x["standard"]) == scheme if scheme else
                            norm_number(x["standard"]) == norm_number(standard))), None)
    if target:
        c.execute("UPDATE certifications SET number=?, issuer=COALESCE(issuer, ?), expiry=COALESCE(?, expiry) "
                  "WHERE id=? AND NOT EXISTS (SELECT 1 FROM certifications WHERE supplier_id=? AND standard=? "
                  "AND number=? AND id<>?)",
                  (number, rec["issuer"] or None, rec["expiry"] or None, target["id"],
                   sup["id"], target["standard"], number, target["id"]))
        cert_id = target["id"]
    else:
        cur = c.execute("INSERT OR IGNORE INTO certifications (supplier_id, standard, number, issuer, expiry, "
                        "source_url, observed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (sup["id"], standard, number, rec["issuer"] or None, rec["expiry"] or None, SOURCE, now()))
        cert_id = cur.lastrowid or c.execute(
            "SELECT id FROM certifications WHERE supplier_id=? AND standard=? AND number=?",
            (sup["id"], standard, number)).fetchone()["id"]
        summary["added"] += 1
    summary["problems" if bad else "verified"] += 1
    # update_cert opens its own connection, so finish this transaction's writes first.
    summary["_todo"].append((cert_id, status, why, not bad))


def apply_export(text: str) -> dict:
    """Record what an IAF Companies-list export proves about the suppliers we hold."""
    summary = {"rows": 0, "matched_suppliers": 0, "verified": 0, "problems": 0, "added": 0,
               "company_only": 0, "unmatched": [], "_todo": []}
    with connect() as c:
        suppliers = [dict(r) for r in c.execute("SELECT id, name FROM suppliers").fetchall()]
    seen: set[int] = set()
    notes: list[tuple[int, str]] = []
    for raw in _records(text):
        rec = normalise(raw)
        if not rec:
            continue
        summary["rows"] += 1
        sup = _find_supplier(rec, suppliers)
        if not sup:
            if rec["company"] not in summary["unmatched"]:
                summary["unmatched"].append(rec["company"])
            continue
        seen.add(sup["id"])
        state = _match_state(rec["match"])
        if state == "none":
            notes.append((sup["id"], "IAF bulk match: no match for this company name."))
        elif state == "loose":
            notes.append((sup["id"], f"IAF bulk match: only a loose match ({rec['company']}); not counted."))
        elif rec["number"]:
            with connect() as c:
                _record_certificate(c, sup, rec, summary)
        else:
            summary["company_only"] += 1
            notes.append((sup["id"], "IAF bulk match: company found, but the file has no certificate number to compare."))
    for cert_id, status, why, ok in summary.pop("_todo"):
        update_cert(cert_id, status=status, method=METHOD, note=why, issuer_accredited=1 if ok else None,
                    final=True)
    for sid, note in notes:
        for cert in get_supplier(sid)["certifications"]:
            if kind_of(cert["standard"]) == "iso" and cert["status"] == "claimed":
                update_cert(cert["id"], note=note)
    summary["matched_suppliers"] = len(seen)
    return summary
