from datetime import datetime

from .db import connect, now
from .models import SupplierExtraction
from .text import domain_of

REPLY_SOURCE = "supplier reply"

FACT_FIELDS = (
    ("product", "products"),
    ("process", "processes"),
    ("material", "materials"),
    ("equipment", "equipment"),
)


def upsert_supplier(ex: SupplierExtraction, url: str, *, supply_figures: list[dict] | None = None) -> int:
    domain, ts = domain_of(url), now()
    name = (ex.company_name or domain).strip()
    with connect() as c:
        row = c.execute("SELECT id FROM suppliers WHERE domain=?", (domain,)).fetchone()
        if row:
            sid = row["id"]
            c.execute(
                "UPDATE suppliers SET name=?, website=?, city=COALESCE(?, city), state=COALESCE(?, state), "
                "phone=COALESCE(?, phone), email=COALESCE(?, email), updated_at=? WHERE id=?",
                (name, url, ex.city or None, ex.state or None, ex.phone or None, ex.email or None, ts, sid),
            )
        else:
            sid = c.execute(
                "INSERT INTO suppliers (domain, name, website, city, state, phone, email, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (domain, name, url, ex.city or None, ex.state or None, ex.phone or None, ex.email or None, ts),
            ).lastrowid

        # A fresh read replaces what the site said last time: stale or mis-extracted claims must not
        # linger. Certificates that were verified (or found to be a problem) are evidence and stay.
        c.execute("DELETE FROM facts WHERE supplier_id=? AND source='website'", (sid,))
        # Details the supplier sent in reply to an RFQ are not on its website, so a re-read keeps them.
        c.execute("DELETE FROM certifications WHERE supplier_id=? AND status IN ('claimed','unverifiable') "
                  "AND COALESCE(source_url, '') <> ?", (sid, REPLY_SOURCE))

        def add_fact(field: str, value: str, source_url: str = url) -> None:
            value = value.strip()
            if value:
                c.execute(
                    "INSERT OR IGNORE INTO facts (supplier_id, field, value, tag, source, source_url, observed_at) "
                    "VALUES (?, ?, ?, 'claimed', 'website', ?, ?)",
                    (sid, field, value, source_url, ts),
                )

        for field, attr in FACT_FIELDS:
            for v in getattr(ex, attr):
                add_fact(field, v)
        if ex.capacity_claim:
            add_fact("capacity", ex.capacity_claim)
        for figure in supply_figures or []:
            add_fact(f"supply_{figure['field']}", figure["value"], figure["url"])
        for cl in ex.certifications:
            c.execute(
                "INSERT OR IGNORE INTO certifications "
                "(supplier_id, standard, number, issuer, scope, expiry, source_url, observed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, cl.standard.strip(), (cl.number or "").strip(), cl.issuer, cl.scope, cl.expiry, url, ts),
            )
    return sid


def link_run(run_id: int, supplier_id: int) -> bool:
    """Attach a supplier to a run; False if it was already attached."""
    with connect() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO run_suppliers (run_id, supplier_id) VALUES (?, ?)", (run_id, supplier_id)
        )
        return cur.rowcount > 0


def run_supplier_ids(run_id: int) -> list[int]:
    with connect() as c:
        rows = c.execute("SELECT supplier_id FROM run_suppliers WHERE run_id=? ORDER BY rowid", (run_id,)).fetchall()
    return [r["supplier_id"] for r in rows]


def get_supplier(supplier_id: int) -> dict | None:
    with connect() as c:
        s = c.execute("SELECT * FROM suppliers WHERE id=?", (supplier_id,)).fetchone()
        if not s:
            return None
        facts = c.execute("SELECT * FROM facts WHERE supplier_id=? ORDER BY field, id", (supplier_id,)).fetchall()
        certs = c.execute("SELECT * FROM certifications WHERE supplier_id=? ORDER BY id", (supplier_id,)).fetchall()
    return {**dict(s), "facts": [dict(f) for f in facts], "certifications": [dict(x) for x in certs]}


def get_cert(cert_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM certifications WHERE id=?", (cert_id,)).fetchone()
    return dict(row) if row else None


_WHERE = {"iso": "IAF CertSearch", "bis": "BIS (BIS Care / manakonline.in)", "nabl": "the NABL portal",
          "other": "the issuer's own lookup"}


def set_manual_result(cert_id: int, result: str, note: str = "") -> dict | None:
    """Record what the user found when checking a certificate on the authority's own website.

    confirmed -> verified (by you); mismatch -> mismatch; not_found -> stays unproven, with the finding noted;
    reset -> back to a plain claim. Written directly (not through update_cert) so a person can correct
    an earlier answer, including undoing a confirmation.
    """
    from .certs import kind_of

    cert = get_cert(cert_id)
    if not cert:
        return None
    kind = kind_of(cert["standard"])
    where, today = _WHERE[kind], datetime.now().strftime("%d %b %Y").lstrip("0")
    unproven = "unverifiable" if kind in ("bis", "nabl") else "claimed"
    status, method, text = {
        "confirmed": ("verified", f"manual_{kind}", f"confirmed by you on {where}, {today}"),
        "mismatch": ("mismatch", f"manual_{kind}", f"you found it does not match on {where}, {today}"),
        "not_found": (unproven, f"manual_{kind}", f"you could not find it on {where}, {today}"),
        "reset": (unproven, f"{kind}_manual" if kind in ("bis", "nabl") else None,
                  "your earlier manual result was removed"),
    }[result]
    full = f"{text}. {note.strip()}" if note.strip() else f"{text}."
    with connect() as c:
        c.execute("UPDATE certifications SET status=?, method=?, note=?, checked_at=? WHERE id=?",
                  (status, method, full, now(), cert_id))
    return get_cert(cert_id)


def add_reply_cert(supplier_id: int, standard: str, number: str = "", issuer: str | None = None,
                   expiry: str | None = None) -> int | None:
    """Record certificate details the supplier sent back, ready to be checked again.

    A matching unproven claim (same kind of certificate, no number or the same number) is filled in rather
    than duplicated. A verified certificate is left alone; a new row is added next to it instead.
    """
    from .certs import kind_of, scheme_of
    from .text import norm_number

    if not get_supplier(supplier_id):
        return None
    standard, number, ts = standard.strip(), number.strip(), now()
    kind, scheme = kind_of(standard), scheme_of(standard)
    with connect() as c:
        rows = c.execute("SELECT * FROM certifications WHERE supplier_id=? AND status<>'verified'",
                         (supplier_id,)).fetchall()
        target = next((r for r in rows if kind_of(r["standard"]) == kind and (scheme_of(r["standard"]) == scheme)
                       and (not r["number"] or norm_number(r["number"]) == norm_number(number))), None)
        if target:
            clash = c.execute("SELECT 1 FROM certifications WHERE supplier_id=? AND standard=? AND number=? AND id<>?",
                              (supplier_id, target["standard"], number, target["id"])).fetchone()
            if not clash:
                c.execute("UPDATE certifications SET number=?, issuer=COALESCE(?, issuer), expiry=COALESCE(?, expiry), "
                          "source_url=?, status='claimed', method=NULL, note=NULL, checked_at=NULL, "
                          "issuer_accredited=NULL, observed_at=? WHERE id=?",
                          (number, issuer or None, expiry or None, REPLY_SOURCE, ts, target["id"]))
                return target["id"]
        # IGNORE: the same certificate already verified stays verified.
        c.execute("INSERT OR IGNORE INTO certifications (supplier_id, standard, number, issuer, expiry, source_url, "
                  "observed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                  (supplier_id, standard, number, issuer or None, expiry or None, REPLY_SOURCE, ts))
        return c.execute("SELECT id FROM certifications WHERE supplier_id=? AND standard=? AND number=?",
                         (supplier_id, standard, number)).fetchone()["id"]


def update_cert(
    cert_id: int,
    *,
    status: str | None = None,
    method: str | None = None,
    note: str | None = None,
    issuer_accredited: int | None = None,
    final: bool = False,
) -> None:
    """Record a check result. A verified certificate is never downgraded; notes accumulate."""
    cur = get_cert(cert_id)
    if not cur:
        return
    if cur["status"] == "verified" and status not in (None, "verified"):
        status = None
    sets, vals = [], []
    if status:
        sets.append("status=?")
        vals.append(status)
    if method:
        sets.append("method=?")
        vals.append(method)
    if note:
        old = cur["note"]
        sets.append("note=?")
        vals.append(f"{old} | {note}" if old and note not in old else (old or note))
    if issuer_accredited is not None:
        sets.append("issuer_accredited=?")
        vals.append(issuer_accredited)
    if final:
        sets.append("checked_at=?")
        vals.append(now())
    if not sets:
        return
    with connect() as c:
        c.execute(f"UPDATE certifications SET {', '.join(sets)} WHERE id=?", (*vals, cert_id))
