import re

from .config import settings
from .llm import structured
from .models import OrderRequest, ParsedOrder, ProductNames

CITY_STATE = {
    "vadodara": "Gujarat", "baroda": "Gujarat", "ahmedabad": "Gujarat", "surat": "Gujarat",
    "rajkot": "Gujarat", "jamnagar": "Gujarat", "mumbai": "Maharashtra", "pune": "Maharashtra",
    "kolhapur": "Maharashtra", "nagpur": "Maharashtra", "ludhiana": "Punjab", "batala": "Punjab",
    "chennai": "Tamil Nadu", "coimbatore": "Tamil Nadu", "kolkata": "West Bengal",
    "howrah": "West Bengal", "delhi": "Delhi", "bengaluru": "Karnataka", "belgaum": "Karnataka",
    "hyderabad": "Telangana",
}

SYSTEM = (
    "You parse a buyer's request for an industrial product made in India. Extract the product, the "
    "Indian city and state if mentioned, and any certificates the buyer explicitly asked for. Always "
    "fill product_terms with 3 to 5 other names the same product is sold or searched under in India. "
    "Example: for 'steel rods' use ['TMT bars', 'steel round bars', 'mild steel rods', 'rebar']. "
    "Leave notes and every other field empty unless the buyer gave that detail."
)
NAMES_SYSTEM = (
    "List 4 other names an industrial buyer in India would use or search for this same product. "
    "Short product names only, no explanations."
)

_SWAPS = (("rods", "bars"), ("rod", "bar"), ("bars", "rods"), ("bar", "rod"))


def _variants(product: str) -> list[str]:
    """Cheap fallback when the model gives no alternative names: swap rod/bar wording."""
    out = []
    for a, b in _SWAPS:
        v = re.sub(rf"\b{a}\b", b, product, flags=re.I)
        if v.lower() != product.lower() and v not in out:
            out.append(v)
    return out

_CITY_RE = re.compile(r"\b(?:in|near|at|around)\s+([A-Za-z][A-Za-z .-]*?)\s*[.?!]*$", re.I)


def _fallback(text: str) -> ParsedOrder:
    m = _CITY_RE.search(text.strip())
    city = m.group(1).strip().title() if m else None
    product = text[: m.start()].strip(" ,.-") if m else text.strip()
    return ParsedOrder(product=product or text.strip(), city=city)


def parse_order(text: str, mode: str = "strict") -> OrderRequest:
    parsed = structured(ParsedOrder, SYSTEM, text) if settings.use_agents else None
    if parsed is None:
        parsed = _fallback(text)
    order = OrderRequest(**parsed.model_dump(), location_mode=mode)
    if order.notes and re.search(r"\b(did not|didn't|no |not )", order.notes, re.I):
        order.notes = None  # the model narrating what is missing, not a buyer requirement
    if len(order.product_terms) < 2 and settings.use_agents:
        names = structured(ProductNames, NAMES_SYSTEM, order.product)
        order.product_terms = [*order.product_terms, *(names.names if names else [])]
    order.product_terms = [t for t in dict.fromkeys([*order.product_terms, *_variants(order.product)])
                           if t.lower() != order.product.lower()]
    if order.city and not order.state:
        order.state = CITY_STATE.get(order.city.lower())
    return order


def clarifying_question(order: OrderRequest) -> str | None:
    if not order.product.strip():
        return "What product do you need (for example TMT bars, forged flanges)?"
    if order.location_mode != "any" and not order.city:
        return "Which city should the suppliers be in (for example Vadodara)?"
    return None
