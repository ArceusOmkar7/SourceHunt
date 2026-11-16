"""Classifying what a supplier calls a "certification"."""
import re

_NABL = re.compile(r"nabl|17025", re.I)
_BIS = re.compile(r"\bbis\b|\bisi\b|cm/?l|\bis[\s:-]*\d{3,5}\b", re.I)
_ISO = re.compile(r"\biso\b|iatf|as\s?9100|ohsas|\b(9001|14001|45001|50001|16949|27001)\b", re.I)

# Business registrations that supplier sites list next to their certificates. They say nothing
# about product quality, so they are dropped at extraction and never scored.
NOT_A_CERT = re.compile(
    r"\bgst(in)?\b|import[\s-]*export|\biec\b|\bpan\b|\bcin\b|\btan\b|udyam|\bmsme\b|\bvat\b|\bdun\b", re.I)

# A real BIS licence number (Scheme I "CM/L-1234567", CRS "R-12345678"). An IS standard such as
# "IS 1786:2008" is the standard the product meets, not a licence.
BIS_LICENCE_NUMBER = re.compile(r"CM\s*/?\s*L[-\s:]*\d{5,10}|\bR[-\s:]*\d{8}\b", re.I)


# Which NABCB scheme table a certificate standard belongs to (matched as a prefix of the table heading).
_SCHEMES = (
    (r"\b9001\b", "quality management systems"),
    (r"\b14001\b", "environmental"),
    (r"\b45001\b|ohsas|\b18001\b", "occupational"),
    (r"\b22000\b", "food safety"),
    (r"\b13485\b", "medical devices"),
    (r"\b27001\b", "information security"),
    (r"\b50001\b", "energy"),
    (r"as\s?9100|\b9100\b", "aerospace"),
    (r"\b20000\b", "information technology service"),
)


def scheme_of(standard: str) -> str | None:
    for pattern, scheme in _SCHEMES:
        if re.search(pattern, standard, re.I):
            return scheme
    return None


def kind_of(standard: str) -> str:
    """nabl | bis | iso | other"""
    if _NABL.search(standard):
        return "nabl"
    if _BIS.search(standard):
        return "bis"
    if _ISO.search(standard):
        return "iso"
    return "other"
