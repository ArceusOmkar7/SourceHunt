"""Exa through its public MCP server (no API key): web_search_exa and web_fetch_exa.

The MCP server is async and has no subpage crawler, so each call opens a short session
(~0.6 s) and `read_page` asks for the page plus a few common subpage URLs in one batched
fetch; pages that do not exist come back as CRAWL_NOT_FOUND lines and are dropped.
"""
import asyncio
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from .config import settings
from .db import connect, now
from .text import domain_of

# Marketplaces and directories: their terms generally forbid automated reading, and
# their data is self-declared, so the agent never fetches them.
BLOCKED_DOMAINS = (
    "indiamart.com", "tradeindia.com", "exportersindia.com", "justdial.com", "alibaba.com",
    "made-in-china.com", "globallinker.com", "sulekha.com", "volza.com", "amazon.in",
    "amazon.com", "flipkart.com", "olx.in", "linkedin.com", "facebook.com",
    "instagram.com", "youtube.com", "wikipedia.org", "quora.com", "reddit.com", "exa.ai",
)

SUBPAGES = ("about-us", "about", "certifications", "quality", "products", "contact-us")
PAGE_CHARS = 3500  # per page; the MCP fetch tool takes one limit for the whole batch

_PAGE_HEAD = re.compile(r"(?m)^# (.+)\nURL: (\S+)\n")
_FETCH_ERR = re.compile(r"(?m)^Error fetching \S+: \S+\s*$")


class ExaUnavailable(RuntimeError):
    pass


def is_blocked(url: str) -> bool:
    d = domain_of(url)
    return any(d == b or d.endswith("." + b) for b in BLOCKED_DOMAINS)


async def _acall(name: str, args: dict) -> str:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(settings.exa_mcp_url) as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            result = await session.call_tool(name, args)
    text = "\n".join(getattr(c, "text", "") or "" for c in result.content)
    if result.is_error:
        raise ExaUnavailable(f"Exa MCP returned an error: {text[:200]}")
    return text


def _call_tool(name: str, args: dict, attempts: int = 2) -> str:
    if not settings.exa_mcp_url:
        raise ExaUnavailable("EXA_MCP_URL is empty")
    last: Exception | None = None
    for i in range(attempts):
        try:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return asyncio.run(_acall(name, args))
            with ThreadPoolExecutor(1) as pool:  # a loop is already running in this thread
                return pool.submit(lambda: asyncio.run(_acall(name, args))).result()
        except Exception as e:
            last = e
            if i + 1 < attempts:
                time.sleep(2)
    raise ExaUnavailable(f"Exa MCP call failed: {last}") from last


def parse_search(text: str) -> list[dict]:
    from .supply import extract_supply

    out = []
    for block in re.split(r"(?m)^Title: ", text)[1:]:
        title, _, rest = block.partition("\n")
        m = re.search(r"(?m)^URL: (\S+)", rest)
        if not m:
            continue
        highlights = rest.split("Highlights:", 1)[1] if "Highlights:" in rest else ""
        snippet = re.sub(r"\s+", " ", highlights.replace("...", " ")).strip()
        # Certification details often occur below a long product description.
        # Keep a narrow excerpt instead of silently losing all of them at 300 chars.
        cert_lines = [line.strip() for line in highlights.splitlines()
                      if re.search(r"\bISO\s*(?:9001|14001|45001|50001|27001|13485|22000)\b", line, re.I)]
        out.append({"title": title.strip(), "url": m.group(1).rstrip(",;"), "snippet": snippet[:300],
                    "certification_excerpt": " ".join(cert_lines)[:1500],
                    "supply_figures": extract_supply(highlights[:12000])})
    return out


def parse_fetch(text: str) -> list[tuple[str, str]]:
    """(url, text) for every page that was fetched; failed URLs are dropped."""
    heads = list(_PAGE_HEAD.finditer(text))
    pages = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = _FETCH_ERR.sub("", text[m.end():end]).strip()
        if body:
            pages.append((m.group(2), f"{m.group(1)}\n{body}"))
    return pages


def search(query: str, num_results: int = 8, objective: str | None = None) -> list[dict]:
    objective = objective or (f"Find the official websites of manufacturers matching: {query}. "
                              "Exclude marketplaces, directories and news articles.")
    text = _call_tool("web_search_exa", {"query": query, "objective": objective, "numResults": num_results})
    return parse_search(text)


def _cache_get(url: str) -> str | None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=settings.page_cache_days)).isoformat(timespec="seconds")
    with connect() as c:
        row = c.execute("SELECT text FROM page_cache WHERE url=? AND fetched_at>=?", (url, cutoff)).fetchone()
    return row["text"] if row else None


def _cache_put(url: str, text: str) -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO page_cache (url, text, fetched_at) VALUES (?, ?, ?)", (url, text, now()))


def read_page(url: str, subpages: int = len(SUBPAGES)) -> str:
    """Page text as markdown, plus common subpages (about, certifications, quality, products...)."""
    cached = _cache_get(url)
    if cached:
        return cached
    p = urlparse(url)
    root = f"{p.scheme}://{p.netloc}/"
    urls = [url, *(root + s for s in SUBPAGES[:subpages] if root + s != url)]
    raw = _call_tool("web_fetch_exa", {"urls": urls, "maxCharacters": PAGE_CHARS})
    pages = parse_fetch(raw)
    if pages:
        parts = [pages[0][1], *(f"--- {u} ---\n{body}" for u, body in pages[1:])]
        text = "\n\n".join(parts)
    else:
        text = _FETCH_ERR.sub("", raw).strip()
    text = text[: settings.page_max_chars]
    if text:
        _cache_put(url, text)
    return text
