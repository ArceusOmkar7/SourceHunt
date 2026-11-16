"""BIS "Products under compulsory certification" (Scheme-I, the ISI mark), from bis.gov.in.

Page: one table per language/encoding variant of the same list: IS number, product, and the
notification (Quality Control Order) reference, which the page prints only on the first row of each
block (a `rowspan`). A product is skipped when its own row says it was de-notified.
"""
import re

from .tables import fetch, parse_tables

URL = "https://www.bis.gov.in/product-certification/products-under-compulsory-certification/scheme-1/?lang=en"
_IS = re.compile(r"^IS\b|^IS/", re.I)


def _is_standard(text: str) -> bool:
    """'IS 1786:2008' yes; the column header 'IS No.' no (a standard always has a number)."""
    return bool(_IS.match(text)) and bool(re.search(r"\d", text))


def parse(html: str) -> tuple[list[dict], int]:
    """(products in force, number of de-notified rows skipped)."""
    products: dict[str, dict] = {}
    denotified = 0
    # Variants of the same list: the cleanest text is table 2, table 1 has the newest additions.
    tables = parse_tables(html)
    order = [t for i, t in enumerate(tables) if i in (2, 1, 0)] if len(tables) >= 3 else tables
    for table in order:
        carry, left = "", 0
        for row in table:
            idx = next((i for i, c in enumerate(row) if _is_standard(c.text)), None)
            if idx is None or idx + 1 >= len(row):
                continue
            standard, product = row[idx].text, row[idx + 1].text
            ref = ""
            if idx + 2 < len(row) and row[idx + 2].text:
                ref, carry, left = row[idx + 2].text, row[idx + 2].text, row[idx + 2].rowspan - 1
            elif left > 0:
                ref, left = carry, left - 1
            if re.search(r"de-?notified", product, re.I):
                denotified += 1
                continue
            product = re.sub(r"^\d(?=[A-Z])", "", product).strip()  # stray footnote digit: "6Stainless"
            key = re.sub(r"[^a-z0-9]", "", standard.lower())
            if key and key not in products:
                products[key] = {"product": product, "indian_standard": standard, "qco_ref": ref[:180]}
    return list(products.values()), denotified


def fetch_products() -> tuple[list[dict], int]:
    return parse(fetch(URL))
