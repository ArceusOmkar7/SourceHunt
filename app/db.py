import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import settings

# How sure we are of a fact: verified (checked against an authority), claimed (the
# supplier says so), inferred (derived by us), unknown.
TAGS = ("verified", "claimed", "inferred", "unknown")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_text TEXT NOT NULL,
    order_json TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    node TEXT NOT NULL,
    message TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    website TEXT,
    city TEXT,
    state TEXT,
    phone TEXT,
    email TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supplier_location_cache (
    supplier_id INTEGER PRIMARY KEY REFERENCES suppliers(id) ON DELETE CASCADE,
    payload TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE CASCADE,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    tag TEXT NOT NULL CHECK (tag IN ('verified','claimed','inferred','unknown')),
    source TEXT,
    source_url TEXT,
    observed_at TEXT NOT NULL,
    UNIQUE (supplier_id, field, value)
);

CREATE TABLE IF NOT EXISTS certifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE CASCADE,
    standard TEXT NOT NULL,
    number TEXT NOT NULL DEFAULT '',
    issuer TEXT,
    scope TEXT,
    expiry TEXT,
    source_url TEXT,
    status TEXT NOT NULL DEFAULT 'claimed'
        CHECK (status IN ('claimed','verified','mismatch','unverifiable')),
    issuer_accredited INTEGER,
    method TEXT,
    note TEXT,
    checked_at TEXT,
    observed_at TEXT NOT NULL,
    UNIQUE (supplier_id, standard, number)
);

CREATE TABLE IF NOT EXISTS run_suppliers (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE CASCADE,
    score REAL,
    rank INTEGER,
    breakdown TEXT,
    rfq TEXT,
    PRIMARY KEY (run_id, supplier_id)
);

CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    state TEXT,
    address TEXT,
    phone TEXT,
    email TEXT,
    website TEXT,
    source TEXT NOT NULL,
    added_at TEXT NOT NULL,
    UNIQUE (name_norm, city, source)
);

CREATE TABLE IF NOT EXISTS qco_products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product TEXT NOT NULL,
    product_norm TEXT NOT NULL,
    indian_standard TEXT NOT NULL DEFAULT '',
    qco_ref TEXT,
    UNIQUE (product_norm, indian_standard)
);

CREATE TABLE IF NOT EXISTS nabcb_bodies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    accreditation_no TEXT NOT NULL DEFAULT '',
    scope TEXT,
    valid_until TEXT,
    UNIQUE (name_norm, accreditation_no, scope)
);

CREATE TABLE IF NOT EXISTS nabl_labs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    certificate_no TEXT NOT NULL DEFAULT '',
    city TEXT,
    state TEXT,
    scope TEXT,
    valid_until TEXT,
    UNIQUE (name_norm, certificate_no)
);

CREATE TABLE IF NOT EXISTS reference_meta (
    kind TEXT PRIMARY KEY,
    source_url TEXT,
    fetched_at TEXT NOT NULL,
    rows INTEGER NOT NULL,
    note TEXT
);

CREATE TABLE IF NOT EXISTS iaf_cache (
    key TEXT PRIMARY KEY,
    response TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS iaf_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    used_at TEXT NOT NULL,
    company TEXT,
    credits INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS iaf_browser_cache (
    key TEXT PRIMARY KEY,
    response TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS iaf_browser_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL,
    used_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nabl_cache (
    key TEXT PRIMARY KEY,
    response TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS page_cache (
    url TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS certipedia_cache (
    query TEXT PRIMARY KEY,
    results TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """The NABCB table once treated (body, certificate number) as unique, which merged a body's schemes
    when it shares one number. It is re-fetchable reference data, so an old table is simply rebuilt."""
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(suppliers)")}
    if columns and "email" not in columns:
        conn.execute("ALTER TABLE suppliers ADD COLUMN email TEXT")
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name='nabcb_bodies'").fetchone()
    if row and "accreditation_no, scope" not in row["sql"]:
        conn.execute("DROP TABLE nabcb_bodies")
        conn.execute("DELETE FROM reference_meta WHERE kind='nabcb'") if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='reference_meta'").fetchone() else None


def init_db() -> None:
    with connect() as conn:
        _migrate(conn)
        conn.executescript(SCHEMA)


def log_event(run_id: int, node: str, message: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO run_events (run_id, ts, node, message) VALUES (?, ?, ?, ?)",
            (run_id, now(), node, message),
        )
