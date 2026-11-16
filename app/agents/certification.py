"""Certification agent: tries to upgrade each claimed certificate using the registries.

Checks and what they prove:
  NABCB table -> the issuing body is accredited in India, for this scheme (certificate still unproven)
  IAF API     -> the company holds the certificate (needs the claimed number to match)
  NABL site   -> nabl-india.org's public certificate check and lab search (number or lab name)
  NABL table  -> a lab claim is backed by an accredited lab (fallback when the site is down)
  BIS         -> no public list or API; recorded as a manual follow-up
Statuses are only upgraded by IAF or NABL; the agent can never invent a "verified".
"""
from langchain.agents import create_agent
from langchain_core.tools import tool

from ..certs import BIS_LICENCE_NUMBER, kind_of, scheme_of
from ..config import settings
from ..db import log_event
from ..iaf import IAFClient
from ..llm import get_llm
from ..registry import check_nabcb, check_nabl
from ..sources import certipedia
from ..sources.nabl_live import NablClient, canonical_number, is_current, valid_until
from ..store import get_cert, get_supplier, update_cert
from ..text import similarity

PROMPT = (
    "You verify the certificates a supplier claims. First call list_claims. Then for each claim: "
    "ISO-style certificates (ISO, IATF, AS9100): call check_issuer_nabcb, then check_certipedia_tuv, "
    "then verify_iaf. "
    "NABL or lab certificates: call check_lab_nabl. BIS or ISI licences and anything else: call "
    "record_manual_followup. Pass the cert_id from list_claims. When every claim has been handled, reply "
    "with one short sentence."
)

def check_issuer(cert_id: int) -> str:
    cert = get_cert(cert_id)
    if not cert:
        return "ERROR: unknown cert_id"
    if not cert["issuer"]:
        update_cert(cert_id, note="no certification body named on the supplier's page")
        return "No issuer named on the page, so the NABCB check is not possible."
    scheme = scheme_of(cert["standard"])
    r = check_nabcb(cert["issuer"], scheme)
    if not r["checked"]:
        update_cert(cert_id, note=f"NABCB not checked: {r['reason']}")
        return f"NABCB not checked: {r['reason']}"
    if r["matched"] and r["scheme_ok"] is False:
        update_cert(cert_id, method="nabcb_list", issuer_accredited=0,
                    note=f"{r['name']} is NABCB-accredited, but not listed for {scheme.split()[0]} "
                         f"certification (listed for: {', '.join(r['schemes'])})")
        return f"{r['name']} is NABCB-accredited, but not for this certificate's scheme."
    if r["matched"] and r["expired"] is not True:
        update_cert(cert_id, method="nabcb_list", issuer_accredited=1,
                    note=f"issuer {r['name']} is NABCB-accredited (no. {r['accreditation_no'] or 'n/a'}, "
                         f"valid until {r['valid_until'] or 'n/a'})")
        return f"Issuer matches NABCB body {r['name']}."
    if r["matched"]:
        update_cert(cert_id, method="nabcb_list", issuer_accredited=0,
                    note=f"issuer {r['name']} NABCB accreditation expired {r['valid_until']}")
        return f"Issuer {r['name']} found but its accreditation expired {r['valid_until']}."
    update_cert(cert_id, note=f"issuer '{cert['issuer']}' not in the NABCB list (may hold foreign accreditation)")
    return "Issuer not in the NABCB list; it may be accredited abroad, so this proves nothing either way."


def check_certipedia(cert_id: int) -> str:
    """Try TÜV Rheinland Certipedia before spending IAF credits.
    Never marks mismatch: not-found just means the cert may be from a different body."""
    cert = get_cert(cert_id)
    if not cert or cert["status"] == "verified":
        return "Already verified."
    if not settings.certipedia_enabled:
        return "Certipedia disabled."
    sup = get_supplier(cert["supplier_id"])
    result = certipedia.check(sup["name"], cert["number"] or "", cert["standard"])
    if result is None:
        return "Certipedia unreachable."
    if result["found"]:
        update_cert(cert_id, status="verified", method="certipedia",
                    note=result["note"], final=True)
        return f"Certipedia: {result['note']}"
    return "Not found on Certipedia (may be from a different certification body)."


def verify_iaf_cert(cert_id: int, iaf_enabled: bool) -> str:
    cert = get_cert(cert_id)
    if not cert:
        return "ERROR: unknown cert_id"
    if cert["status"] == "verified":
        return "Already verified (skipping IAF)."
    if kind_of(cert["standard"]) != "iso":
        return "Not an ISO-style certificate; IAF CertSearch does not apply."
    if not iaf_enabled:
        update_cert(cert_id, note="IAF check skipped (supplier outside the verification shortlist)", final=True)
        return "IAF check skipped: this supplier is outside the shortlist (saves credits)."
    sup = get_supplier(cert["supplier_id"])
    res = IAFClient().verify(sup["name"], [cert["number"]] if cert["number"] else [])
    if res.status == "verified":
        update_cert(cert_id, status="verified", method="iaf_api", note=f"IAF CertSearch: {res.detail}", final=True)
    elif res.status in ("company_found", "not_found"):
        update_cert(cert_id, method="iaf_api", note=f"IAF CertSearch: {res.detail}", final=True)
    else:
        update_cert(cert_id, note=f"IAF not run: {res.detail}", final=True)
    return f"IAF result: {res.status} ({res.detail})."


def _apply_lab(cert: dict, sup: dict, rec: dict, by: str) -> str:
    cab, num = rec.get("cab_name", "?"), rec.get("certificate_number") or rec.get("certificate_no") or "?"
    if by == "number" and similarity(sup["name"], cab) < 0.92:
        update_cert(cert["id"], method="nabl_live", final=True,
                    note=f"NABL: {num} is real but belongs to {cab}, not {sup['name']} "
                         "(it may be the outside lab that tests their products)")
        return f"Certificate {num} belongs to another organisation ({cab})."
    where = ", ".join(x for x in (rec.get("city"), rec.get("state")) if x)
    if is_current(rec):
        update_cert(cert["id"], status="verified", method="nabl_live", final=True,
                    note=f"NABL (nabl-india.org): {cab}, {num}, {rec.get('field') or 'lab'}"
                         f"{', ' + where if where else ''}, valid until {valid_until(rec) or 'n/a'}")
        return f"Verified on nabl-india.org: {cab} ({num})."
    update_cert(cert["id"], status="mismatch", method="nabl_live", final=True,
                note=f"NABL (nabl-india.org): {cab}, {num} is not current "
                     f"({rec.get('status') or rec.get('application_status') or 'status n/a'}, "
                     f"validity {rec.get('validity') or 'n/a'})")
    return f"{cab} ({num}) is not currently accredited."


def check_lab_live(cert: dict, sup: dict) -> str | None:
    """Ask nabl-india.org; None when it could not answer, so the saved-list/manual path runs instead."""
    client = NablClient()
    num = canonical_number(cert["number"])
    if num:
        res = client.verify_number(num)
        if res.status == "found":
            return _apply_lab(cert, sup, res.record, "number")
        if res.status == "not_found":
            update_cert(cert["id"], status="mismatch", method="nabl_live", final=True,
                        note=f"{res.detail} (checked on nabl-india.org)")
            return res.detail
    names = [n for n in (sup["name"], cert["issuer"]) if n]
    for name in names:
        items = client.search_name(name)
        if items is None:
            return None
        best = max(items, key=lambda i: similarity(name, i.get("cab_name")), default=None)
        if best and similarity(name, best.get("cab_name")) >= 0.92:
            return _apply_lab(cert, sup, best, "name")
    update_cert(cert["id"], method="nabl_live", final=True,
                note=f"no NABL-accredited lab named like '{sup['name']}' on nabl-india.org"
                     + (f"; certificate number '{cert['number']}' is not in NABL's format" if cert["number"] else ""))
    return "No matching lab on nabl-india.org."


def check_lab(cert_id: int) -> str:
    cert = get_cert(cert_id)
    if not cert:
        return "ERROR: unknown cert_id"
    sup = get_supplier(cert["supplier_id"])
    if settings.nabl_live:
        msg = check_lab_live(cert, sup)
        if msg:
            return msg
    r = check_nabl(sup["name"], cert["number"] or None)
    if r["checked"] and not r["matched"] and cert["issuer"]:
        r = check_nabl(cert["issuer"], cert["number"] or None)
    if not r["checked"]:
        # NABL publishes no bulk list: its portal is a search form. Treat it like BIS: a manual follow-up.
        ref = f"certificate {cert['number']}" if cert["number"] else f"lab name '{sup['name']}'"
        update_cert(cert_id, status="unverifiable", method="nabl_manual", final=True,
                    note=f"NABL has no public list to check against: search {ref} at nablwp.qci.org.in")
        return "NABL has no public list; recorded as a manual follow-up."
    if r["matched"] and r["expired"] is not True:
        update_cert(cert_id, status="verified", method="nabl_list",
                    note=f"lab {r['name']} found in NABL list (cert {r['certificate_no'] or 'n/a'})", final=True)
        return f"Lab {r['name']} is in the NABL list."
    if r["matched"]:
        update_cert(cert_id, status="mismatch", method="nabl_list",
                    note=f"lab {r['name']} NABL accreditation expired {r['valid_until']}", final=True)
        return f"Lab found but accreditation expired {r['valid_until']}."
    update_cert(cert_id, method="nabl_list", note="lab not found in the saved NABL list", final=True)
    return "Lab not found in the saved NABL list."


def mark_manual(cert_id: int) -> str:
    cert = get_cert(cert_id)
    if not cert:
        return "ERROR: unknown cert_id"
    if kind_of(cert["standard"]) == "bis":
        if cert["number"] and not BIS_LICENCE_NUMBER.search(cert["number"]):
            note = (f"'{cert['number']}' is not in BIS licence format (CM/L-1234567 or R-12345678); "
                    "ask the supplier for the licence number printed on the licence")
        elif cert["number"]:
            note = f"no public BIS API: verify licence {cert['number']} on BIS Care or manakonline.in"
        else:
            note = "BIS licence claimed but no licence number published; ask the supplier for it"
        update_cert(cert_id, status="unverifiable", method="bis_manual", note=note, final=True)
    else:
        update_cert(cert_id, status="unverifiable", method="no_route",
                    note="no automated check exists for this certificate type", final=True)
    return "Recorded as a manual follow-up."


def check_cert(cert_id: int, iaf_enabled: bool) -> None:
    """The standard checks for one certificate, chosen by its kind."""
    cert = get_cert(cert_id)
    if not cert:
        return
    kind = kind_of(cert["standard"])
    if kind == "iso":
        check_issuer(cert_id)
        check_certipedia(cert_id)       # TÜV Rheinland public DB (free, no credits)
        verify_iaf_cert(cert_id, iaf_enabled)
    elif kind == "nabl":
        check_lab(cert_id)
    else:
        mark_manual(cert_id)


def ensure_checked(supplier_id: int, iaf_enabled: bool) -> int:
    """Guard: run the standard checks for any certificate the agent left untouched."""
    handled = 0
    sup = get_supplier(supplier_id)
    for cert in sup["certifications"]:
        if cert["checked_at"]:
            continue
        check_cert(cert["id"], iaf_enabled)
        handled += 1
    return handled


def build_tools(supplier_id: int, iaf_enabled: bool) -> list:
    @tool
    def list_claims() -> str:
        """List this supplier's claimed certificates with their cert_id, standard, number, issuer and status."""
        certs = get_supplier(supplier_id)["certifications"]
        if not certs:
            return "This supplier claims no certificates."
        return "\n".join(
            f"cert_id={c['id']} | {c['standard']} | number={c['number'] or 'none'} | "
            f"issuer={c['issuer'] or 'none'} | status={c['status']}" for c in certs)

    def guarded(cert_id: int, kinds: tuple[str, ...], use: str) -> str | None:
        """A small model sometimes picks the wrong tool; refuse without touching the record."""
        c = get_cert(cert_id)
        if not c or c["supplier_id"] != supplier_id:
            return "ERROR: cert_id does not belong to this supplier"
        if kind_of(c["standard"]) not in kinds:
            return f"WRONG TOOL: '{c['standard']}' is a {kind_of(c['standard'])} certificate; {use}"
        return None

    @tool
    def check_issuer_nabcb(cert_id: int) -> str:
        """Check whether the body that issued this ISO-style certificate is in the saved NABCB list of accredited bodies."""
        return guarded(cert_id, ("iso",), "use record_manual_followup or check_lab_nabl instead") or check_issuer(cert_id)

    @tool
    def check_certipedia_tuv(cert_id: int) -> str:
        """Check TÜV Rheinland's public Certipedia database for this ISO-style certificate (free, no credits)."""
        return guarded(cert_id, ("iso",), "use check_lab_nabl or record_manual_followup instead") or check_certipedia(cert_id)

    @tool
    def verify_iaf(cert_id: int) -> str:
        """Verify an ISO-style certificate with the IAF CertSearch API (uses limited credits; cached)."""
        return (guarded(cert_id, ("iso",), "use record_manual_followup or check_lab_nabl instead")
                or verify_iaf_cert(cert_id, iaf_enabled))

    @tool
    def check_lab_nabl(cert_id: int) -> str:
        """Check a NABL or lab-accreditation claim against the saved NABL list of accredited laboratories."""
        return guarded(cert_id, ("nabl",), "use check_issuer_nabcb/verify_iaf (ISO) or record_manual_followup (BIS)") \
            or check_lab(cert_id)

    @tool
    def record_manual_followup(cert_id: int) -> str:
        """Record a BIS or ISI licence, or a certificate of another type, as a manual follow-up. Not for ISO or NABL certificates."""
        return guarded(cert_id, ("bis", "other"), "use check_issuer_nabcb/verify_iaf (ISO) or check_lab_nabl") \
            or mark_manual(cert_id)

    return [list_claims, check_issuer_nabcb, check_certipedia_tuv, verify_iaf, check_lab_nabl, record_manual_followup]


def run_certification(run_id: int, supplier_id: int, iaf_enabled: bool) -> None:
    sup = get_supplier(supplier_id)
    if settings.iaf_browser_enabled and iaf_enabled:
        from ..iaf_browser import apply_result, worker
        result = worker.lookup(sup)
        saved = apply_result(supplier_id, result)
        log_event(run_id, "certification", f"{sup['name']}: IAF website {result['status']}; "
                  f"{saved} certificate(s) saved. {result['detail']}")
        sup = get_supplier(supplier_id)
    if not sup["certifications"]:
        log_event(run_id, "certification", f"{sup['name']}: no certificate claims to check")
        return
    if settings.use_agents:
        try:
            agent = create_agent(get_llm(), build_tools(supplier_id, iaf_enabled), system_prompt=PROMPT)
            agent.invoke(
                {"messages": [("user", f"Verify the certificates claimed by {sup['name']}.")]},
                config={"recursion_limit": settings.agent_recursion_limit},
            )
        except Exception as e:
            log_event(run_id, "certification", f"{sup['name']}: agent stopped: {e}")
    left = ensure_checked(supplier_id, iaf_enabled)
    log_event(run_id, "certification",
              f"{sup['name']}: checked ({'guard finished ' + str(left) if left else 'agent covered all'})"
              f"{'; IAF enabled' if iaf_enabled else ''}")
