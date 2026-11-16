"""Refresh the reference tables from the official pages.

A refresh replaces a whole table, so withdrawn bodies and de-notified products disappear. It refuses to
write if the page now yields far fewer rows than expected, which means the publisher changed the layout:
keeping the old data is better than wiping it.
"""
from .. import qco, registry
from ..text import norm_name
from . import bis, nabcb
from .tables import SourceError

MIN_ROWS = {"nabcb": 50, "bis": 300}
KINDS = ("nabcb", "bis")


def refresh_nabcb() -> dict:
    rows, suspended = nabcb.fetch_bodies()
    suspended_norm = {norm_name(n) for n in suspended}
    kept = [r for r in rows if norm_name(r["name"]) not in suspended_norm]
    if len(kept) < MIN_ROWS["nabcb"]:
        raise SourceError(f"NABCB page gave only {len(kept)} rows (expected at least {MIN_ROWS['nabcb']}); "
                          "its layout may have changed, so nothing was changed")
    registry.replace_nabcb(kept)
    note = f"{len(rows) - len(kept)} suspended removed" if len(rows) != len(kept) else ""
    registry.record_meta("nabcb", nabcb.URL, len(kept), note)
    return {"kind": "nabcb", "rows": len(kept), "removed_suspended": len(rows) - len(kept)}


def refresh_bis() -> dict:
    products, denotified = bis.fetch_products()
    if len(products) < MIN_ROWS["bis"]:
        raise SourceError(f"BIS page gave only {len(products)} products (expected at least {MIN_ROWS['bis']}); "
                          "its layout may have changed, so nothing was changed")
    qco.replace_qco(products)
    registry.record_meta("bis", bis.URL, len(products), f"{denotified} de-notified products left out")
    return {"kind": "bis", "rows": len(products), "denotified_skipped": denotified}


def refresh(kind: str) -> list[dict]:
    """Results per source. With "all", one failing source does not undo the other: its entry carries an
    `error` instead. Raises only when nothing could be refreshed."""
    if kind == "all":
        out, failed = [], 0
        for name, fn in (("nabcb", refresh_nabcb), ("bis", refresh_bis)):
            try:
                out.append(fn())
            except SourceError as e:
                failed += 1
                out.append({"kind": name, "error": str(e)})
        if failed == len(out):
            raise SourceError("; ".join(r["error"] for r in out))
        return out
    if kind == "nabcb":
        return [refresh_nabcb()]
    if kind == "bis":
        return [refresh_bis()]
    raise SourceError(f"unknown source {kind!r}; use one of {', '.join(KINDS)} or all")
