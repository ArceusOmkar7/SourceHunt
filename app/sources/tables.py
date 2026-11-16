"""Small, dependency-free HTML table reader and fetcher for the official registry pages."""
import re
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser

import httpx

USER_AGENT = "Mozilla/5.0 (compatible; SupplierSearch/1.0; student research project)"


class SourceError(RuntimeError):
    pass


@dataclass
class Cell:
    text: str
    rowspan: int = 1


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[Cell]]] = []
        self._row: list[Cell] | None = None
        self._cell: list[str] | None = None
        self._span = 1

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            m = re.match(r"\d+", a.get("rowspan") or "1")
            self._span = int(m.group()) if m else 1
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(Cell(clean("".join(self._cell)), self._span))
            self._cell = None
        elif tag == "tr" and self._row is not None and self.tables:
            self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def clean(s: str) -> str:
    """Whitespace-collapsed text; the replacement character some pages ship becomes a dash."""
    return re.sub(r"\s+", " ", unescape(s).replace("�", "-").replace("\xa0", " ")).strip()


def parse_tables(html: str) -> list[list[list[Cell]]]:
    """Every table as rows of cells. HTML-commented rows are dropped: the publisher hid them."""
    p = _Parser()
    p.feed(re.sub(r"<!--.*?-->", "", html, flags=re.S))
    return p.tables


def fetch(url: str, timeout: float = 45.0, attempts: int = 2) -> str:
    """One polite GET, retried once: these government sites are sometimes slow."""
    last: Exception | None = None
    for _ in range(attempts):
        try:
            resp = httpx.get(url, timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError as e:
            last = e
            continue
        if resp.status_code != 200:
            raise SourceError(f"{url} answered HTTP {resp.status_code}")
        return resp.text
    raise SourceError(f"could not reach {url} ({type(last).__name__}); try again in a minute") from last
