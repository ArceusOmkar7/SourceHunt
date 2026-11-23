"""Extract explicit, sourced supply figures without estimating availability."""

import re

from .text import domain_of, norm_name

LABELS = {
    "capacity": r"(?:(?:annual|monthly|installed|production|manufacturing)\s+)+capacity",
    "supply_rate": r"supply\s+(?:ability|capacity|rate)",
    "minimum_order": r"min(?:imum)?\.?\s+order(?:\s+(?:quantity|size))?|moq",
    "lead_time": r"(?:delivery|lead|dispatch)\s+time",
}
NUMBER = r"\d[\d,]*(?:\.\d+)?(?:\s*[-–]\s*\d[\d,]*(?:\.\d+)?)?"
UNIT = r"(?:kilograms?|kgs?|metric\s+ton(?:ne)?s?|ton(?:ne)?s?|mtpa|mt|pieces?|pcs|units?|meters?|metres?|mtrs?|bundles?|rolls?|sets?|boxes?|hours?|days?|weeks?|months?)"
PERIOD = r"(?:per\s+|/\s*)(?:day|week|month|year|annum)"
VALUE = rf"(?:approx\.?\s+|up to\s+)?{NUMBER}\s*{UNIT}(?:\s*{PERIOD})?"
COMPARISON = re.compile(r"^\s*(?:[#*]+\s*)?(?:compare with|similar products|related products|you may also like|recommended products)\b", re.I | re.M)


def extract_supply(text: str) -> list[dict]:
    """Read labelled prose, table cells and label/value lines before comparison widgets."""
    text = COMPARISON.split(text, maxsplit=1)[0]
    figures = []
    for field, label in LABELS.items():
        value_pattern = rf"{VALUE}|{NUMBER}\s+{PERIOD}" if field == "supply_rate" else VALUE
        pattern = re.compile(rf"\b(?:{label})\b[\s|:*=–-]*(?:is\s+|of\s+|about\s+)?({value_pattern})(?![\w,.])", re.I)
        values = list(dict.fromkeys(" ".join(match[1].split()) for match in pattern.finditer(text)))
        for value in values[:3]:
            figure = {"field": field, "value": value}
            if field == "supply_rate" and re.fullmatch(rf"{NUMBER}\s+{PERIOD}", value, re.I):
                figure["value"] += " (unit not stated)"
            figures.append(figure)
    return figures


def company_supply(text: str, url: str) -> list[dict]:
    parts = re.split(r"(?m)^--- (https?://\S+) ---\s*$", text)
    pages = [(url, parts[0]), *zip(parts[1::2], parts[2::2])]
    return [{**figure, "url": page, "source": "Company website"}
            for page, body in pages if domain_of(page) == domain_of(url)
            for figure in extract_supply(body)]


def matching_listing(product_title: str, terms: list[str]) -> bool:
    def tokens(text):
        return {word.removesuffix("s") for word in norm_name(text).split() if len(word) > 2 or word.isdigit()}

    title_words = tokens(product_title)
    return any(words and words <= title_words for words in map(tokens, terms))
