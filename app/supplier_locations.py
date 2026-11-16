"""Resolve a selected supplier from its own public contact page, never a city centroid."""
import ipaddress
import json
import re
import socket
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlparse

import httpx

from .db import connect, now
from .exa_client import is_blocked
from .text import domain_of

UA = "SupplierSearch/1.0 (public business location lookup)"


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.links, self.frames, self.scripts, self.text = [], [], [], []
        self.script = None
        self.ignore = 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.ignore += 1
        if tag == "script" and attrs.get("type", "").lower() == "application/ld+json":
            self.script = []
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag == "iframe":
            self.frames.append(attrs.get("src") or attrs.get("data-src") or "")

    def handle_endtag(self, tag):
        if tag == "script" and self.script is not None:
            self.scripts.append("".join(self.script))
            self.script = None
        if tag in ("script", "style"):
            self.ignore = max(0, self.ignore - 1)

    def handle_data(self, text):
        if self.script is not None:
            self.script.append(text)
        if not self.ignore and text.strip():
            self.text.append(re.sub(r"\s+", " ", text).strip())


def _objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from _objects(child)


def _coordinates(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
        if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon):
            return lat, lon
    except (ValueError, TypeError):
        pass
    return None


def _address(obj):
    if isinstance(obj, str):
        return obj.strip()[:500]
    if isinstance(obj, dict):
        return ", ".join(str(obj[k]) for k in ("streetAddress", "addressLocality", "addressRegion", "postalCode") if obj.get(k))[:500]
    return ""


def parse_location(text: str, source_url: str, city: str | None = None) -> dict:
    page = Page(text)
    address = ""
    for script in page.scripts:
        try:
            data = json.loads(script)
        except ValueError:
            continue
        for obj in _objects(data):
            if obj.get("address") and not address:
                address = _address(obj["address"])
            geo = obj.get("geo")
            # Require a business/entity-level geo object, not a random number anywhere in the page.
            if isinstance(geo, dict) and (point := _coordinates(geo.get("latitude"), geo.get("longitude"))):
                return {"status": "coordinates", "latitude": point[0], "longitude": point[1],
                        "address": _address(obj.get("address")) or address, "source_url": source_url}
    for frame in page.frames:
        frame = urljoin(source_url, unescape(frame))
        url = urlparse(frame)
        if url.scheme == "https" and url.hostname in ("www.google.com", "maps.google.com", "maps.google.co.in", "www.google.co.in") and not url.username and not url.password and (
            url.path.startswith("/maps/embed") or url.path == "/maps" and "output=embed" in url.query
        ):
            return {"status": "supplier_map", "embed_url": frame, "address": address, "source_url": source_url}
    if not address:
        # Address text is copied from a published block, without an LLM guessing a location.
        labels = ("manufacturing plant", "factory address", "plant address", "registered office", "corporate office", "address")
        for label in labels:
            for i, line in enumerate(page.text[:-1]):
                if line.lower().rstrip(": ") == label:
                    parts = []
                    for part in page.text[i + 1:i + 5]:
                        if part.lower().rstrip(": ") in labels or re.match(r"(?:select|phone|email|e-mail|contact us)\b", part, re.I):
                            break
                        parts.append(part)
                        if re.search(r"\b\d{6}\b", part) or city and city.lower() in part.lower():
                            break
                    candidate = " ".join(parts)
                    if 15 <= len(candidate) <= 500 and re.search(r"\d", candidate):
                        address = candidate
                        break
            if address:
                break
    if not address and city:
        address = next((line for line in page.text if 25 <= len(line) <= 500 and city.lower() in line.lower()
                        and re.search(r"\d", line) and re.search(r"\b(plot|floor|road|street|village|gidc|estate)\b", line, re.I)), "")
    return {"status": "address" if address else "not_found", "address": address, "source_url": source_url if address else None}


def _public_url(url):
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or p.port not in (None, 80, 443) or is_blocked(url):
        raise ValueError("Not a public supplier URL")
    addresses = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(entry[4][0]).is_global for entry in addresses):
        raise ValueError("Not a public supplier host")


def _read(url):
    # Validate redirects too; supplier URLs originate in untrusted web results.
    for _ in range(4):
        _public_url(url)
        with httpx.Client(timeout=8, headers={"User-Agent": UA}, follow_redirects=False) as http:
            with http.stream("GET", url) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                if "text/html" not in response.headers.get("content-type", ""):
                    raise ValueError("Not an HTML contact page")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > 1_500_000:
                        raise ValueError("Contact page too large")
                    chunks.append(chunk)
                return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace"), url
    raise ValueError("Too many redirects")


def _finish(result, supplier):
    query = ", ".join(str(v) for v in (supplier["name"], result.get("address"), supplier.get("city"), supplier.get("state"), "India") if v)
    point = _coordinates(result.get("latitude"), result.get("longitude"))
    if point:
        query = f"{point[0]},{point[1]}"
    result["maps_url"] = "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": query})
    if result["status"] != "supplier_map":
        # Public browser embed. A name/address search is explicitly labelled as a search, not an exact pin.
        result["embed_url"] = "https://maps.google.com/maps?" + urlencode({"q": query, "z": 17, "output": "embed"})
    result["supplier_id"] = supplier["id"]
    return result


def locate_supplier(supplier: dict) -> dict:
    with connect() as db:
        cached = db.execute("SELECT payload,fetched_at FROM supplier_location_cache WHERE supplier_id=?", (supplier["id"],)).fetchone()
    if cached:
        result = json.loads(cached["payload"])
        ttl = timedelta(days=7) if result["status"] != "not_found" else timedelta(minutes=30)
        if result.get("resolver_version") == 2 and datetime.fromisoformat(cached["fetched_at"]) + ttl > datetime.now(timezone.utc):
            return _finish(result, supplier)
    result = {"status": "not_found", "address": "", "source_url": None}
    website = supplier.get("website")
    if website:
        try:
            html, source = _read(website)
            result = parse_location(html, source, supplier.get("city"))
            if result["status"] not in ("coordinates", "supplier_map"):
                page = Page(html)
                contacts = []
                for href in page.links:
                    candidate = urljoin(source, href).split("#")[0]
                    if domain_of(candidate) == domain_of(source) and re.search(r"contact", urlparse(candidate).path, re.I) and candidate not in contacts:
                        contacts.append(candidate)
                for url in contacts[:2]:
                    try:
                        content, source = _read(url)
                        found = parse_location(content, source, supplier.get("city"))
                    except (httpx.HTTPError, ValueError, OSError):
                        continue
                    if found["status"] in ("coordinates", "supplier_map", "address"):
                        result = found
                    if found["status"] in ("coordinates", "supplier_map"):
                        break
        except (httpx.HTTPError, ValueError, OSError):
            pass  # Do not bypass blocked websites; a labelled Maps search remains available.
    result["resolver_version"] = 2
    with connect() as db:
        db.execute("INSERT OR REPLACE INTO supplier_location_cache (supplier_id,payload,fetched_at) VALUES (?,?,?)",
                   (supplier["id"], json.dumps(result), now()))
    return _finish(result, supplier)
