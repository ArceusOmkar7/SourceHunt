import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import urlparse

_STOP = {"pvt", "private", "ltd", "limited", "llp", "inc", "co", "company", "corp",
         "corporation", "the", "and", "of"}
# Words that appear in many body/lab names, so sharing only these proves nothing.
_GENERIC = {"group", "certification", "certifications", "services", "service",
            "international", "management", "systems", "system", "quality", "assurance",
            "south", "asia", "india", "global", "testing", "laboratory", "laboratories",
            "labs", "lab", "industries", "industry", "engineering", "enterprises"}


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


_CANON = {"laboratory": "lab", "laboratories": "lab", "labs": "lab"}


def norm_name(s: str | None) -> str:
    """Lowercase, accent-free, punctuation-free name without legal suffixes."""
    if not s:
        return ""
    s = strip_accents(s).lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(_CANON.get(t, t) for t in s.split() if t not in _STOP)


def similarity(a: str | None, b: str | None) -> float:
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(na.split()), set(nb.split())
    small, large = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    distinctive = {t for t in small if t not in _GENERIC and len(t) >= 3}
    if distinctive and small <= large:
        return 0.92
    return SequenceMatcher(None, na, nb).ratio()


def norm_number(s: str | None) -> str:
    """Certificate/licence numbers compared without spaces, dashes or case."""
    return re.sub(r"[^A-Za-z0-9]", "", s or "").upper()


def domain_of(url: str) -> str:
    host = urlparse(url if "://" in url else f"https://{url}").netloc.lower()
    return host[4:] if host.startswith("www.") else host
