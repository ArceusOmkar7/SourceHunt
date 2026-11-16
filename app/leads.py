"""Discovery leads from sources that are not live web search: EPC catalogues, MCA company
master data and any CSV you prepare. Leads are unverified names; the discovery agent
looks up their websites and reads them like any other candidate."""
from pathlib import Path

from .db import connect, now
from .llm import structured
from .models import LeadList, OrderRequest
from .registry import pick, read_rows
from .text import norm_name


def _insert(c, *, name: str, city: str | None, state: str | None, address: str | None,
            phone: str | None, email: str | None, website: str | None, source: str) -> int:
    cur = c.execute(
        "INSERT OR IGNORE INTO leads (name, name_norm, city, state, address, phone, email, website, source, added_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (name, norm_name(name), (city or "").strip(), state, address, phone, email, website, source, now()),
    )
    return cur.rowcount


def load_leads_csv(path: str | Path, source: str = "csv") -> int:
    n = 0
    with connect() as c:
        for r in read_rows(path):
            name = pick(r, "name", "company_name", "company")
            if name:
                n += _insert(c, name=name, city=pick(r, "city"), state=pick(r, "state"),
                             address=pick(r, "address"), phone=pick(r, "phone"), email=pick(r, "email"),
                             website=pick(r, "website", "url"), source=source)
    return n


def load_mca_csv(path: str | Path, state: str | None = None, city: str | None = None,
                 keywords: tuple[str, ...] = ()) -> int:
    """Filter the data.gov.in company master CSV down to active companies in one place.

    Column names are matched loosely; the file format has changed between releases.
    """
    n = 0
    kws = [k.lower() for k in keywords]
    with connect() as c:
        for r in read_rows(path):
            name = pick(r, "company_name", "name")
            if not name:
                continue
            status = (pick(r, "company_status", "status") or "active").lower()
            if "active" not in status:
                continue
            address = pick(r, "registered_office_address", "address") or ""
            row_state = pick(r, "registered_state", "state") or ""
            activity = pick(r, "principal_business_activity_as_per_cin", "principal_business_activity") or ""
            if state and state.lower() not in row_state.lower() and state.lower() not in address.lower():
                continue
            if city and city.lower() not in address.lower():
                continue
            if kws and not any(k in f"{name} {activity}".lower() for k in kws):
                continue
            n += _insert(c, name=name, city=city, state=state or row_state or None, address=address,
                         phone=None, email=pick(r, "email_addr", "email"), website=None, source="mca")
    return n


def load_epc_pdf(path: str | Path, source: str = "epc_pdf") -> int:
    """Best effort: pull company names and contacts out of an EPC catalogue PDF with the LLM."""
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
    n = 0
    with connect() as c:
        for i in range(0, len(text), 3000):
            chunk = text[i:i + 3000]
            found = structured(
                LeadList,
                "List the companies named in this catalogue text with their city, phone, email and website "
                "exactly as written. Skip anything that is not a company. Leave unknown fields empty.",
                chunk,
            )
            for co in (found.companies if found else []):
                if co.name.strip():
                    n += _insert(c, name=co.name.strip(), city=co.city, state=co.state, address=None,
                                 phone=co.phone, email=co.email, website=co.website, source=source)
    return n


def leads_for(order: OrderRequest, limit: int = 20) -> list[dict]:
    with connect() as c:
        if order.city and order.location_mode != "any":
            city = order.city.lower()
            rows = c.execute(
                "SELECT * FROM leads WHERE lower(city)=? OR lower(address) LIKE ? ORDER BY id LIMIT ?",
                (city, f"%{city}%", limit),
            ).fetchall()
        else:
            rows = c.execute("SELECT * FROM leads ORDER BY id LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
