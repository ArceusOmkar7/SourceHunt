"""BIS products under compulsory certification (Quality Control Orders): which products legally
need a BIS licence.

The list is refreshed from BIS's own page (see sources/bis.py) or loaded from CSV (columns:
product, indian_standard, qco_ref). Matching is by keywords, so a match means "a BIS licence may be
required", and the user should confirm on the BIS site.
"""
from pathlib import Path

from .db import connect
from .registry import pick, read_rows
from .text import norm_name

_STOP = {"product", "products", "for", "the", "with", "grade", "grades", "industrial", "general",
         "and", "of", "specification", "type"}
# A material in the buyer's words must also be in the BIS product: copper rods are not steel rods.
_MATERIALS = {"steel", "iron", "copper", "aluminium", "aluminum", "stainless", "brass", "zinc", "tin",
              "nickel", "lead", "bronze"}
# Trade names that a BIS product title spells out differently.
_ALIASES = {
    "tmt": {"deformed", "reinforcement", "concrete", "steel"},
    "rebar": {"deformed", "reinforcement", "concrete", "steel"},
    "rebars": {"deformed", "reinforcement", "concrete", "steel"},
}


def _tokens(s: str) -> set[str]:
    out: set[str] = set()
    for t in norm_name(s).split():
        if len(t) >= 3 and t not in _STOP:
            out.add(t)
            out |= _ALIASES.get(t, set())
    return out


def load_qco(path: str | Path) -> int:
    n = 0
    with connect() as c:
        for r in read_rows(path):
            product = pick(r, "product", "product_name", "item")
            if not product:
                continue
            cur = c.execute(
                "INSERT OR REPLACE INTO qco_products (product, product_norm, indian_standard, qco_ref) "
                "VALUES (?, ?, ?, ?)",
                (product, norm_name(product), pick(r, "indian_standard", "standard", "is_number", "is") or "",
                 pick(r, "qco_ref", "qco", "order")),
            )
            n += cur.rowcount
    return n


def replace_qco(rows: list[dict]) -> int:
    """Swap the whole table for a fresh copy of BIS's list (so de-notified products disappear)."""
    with connect() as c:
        c.execute("DELETE FROM qco_products")
        for r in rows:
            c.execute(
                "INSERT OR REPLACE INTO qco_products (product, product_norm, indian_standard, qco_ref) "
                "VALUES (?, ?, ?, ?)",
                (r["product"], norm_name(r["product"]), r.get("indian_standard") or "", r.get("qco_ref")))
    return len(rows)


def find_qco(terms: list[str]) -> list[dict]:
    wanted = [t for t in (_tokens(x) for x in terms) if t]
    if not wanted:
        return []
    with connect() as c:
        rows = c.execute("SELECT * FROM qco_products").fetchall()
    out = []
    for r in rows:
        product = _tokens(r["product"])
        if not product:
            continue
        best, most_shared = 0.0, 0
        for term in wanted:
            materials = term & _MATERIALS
            if materials and not materials & product:
                continue
            shared = (term & product) - _MATERIALS
            if shared:
                best = max(best, len(shared) / min(len(product - _MATERIALS) or 1, len(term - _MATERIALS) or 1))
                most_shared = max(most_shared, len(shared))
        if best >= 0.5:
            out.append({"product": r["product"], "indian_standard": r["indian_standard"],
                        "qco_ref": r["qco_ref"], "match": round(best, 2), "_shared": most_shared})
    # More shared words means a more specific match, so it outranks a short, loosely related title.
    out.sort(key=lambda x: (-x["_shared"], -x["match"], len(x["product"])))
    return [{k: v for k, v in m.items() if k != "_shared"} for m in out[:5]]
