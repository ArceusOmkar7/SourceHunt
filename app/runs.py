import json
from datetime import datetime, timedelta, timezone

from .db import connect, now


def create_run(order_text: str, order: dict | None = None) -> int:
    meta = {"order": order} if order else {}
    with connect() as c:
        return c.execute(
            "INSERT INTO runs (order_text, order_json, status, created_at) VALUES (?, ?, 'queued', ?)",
            (order_text, json.dumps(meta), now()),
        ).lastrowid


def fail_stale_runs(max_idle_minutes: int = 15) -> int:
    """Mark runs that stopped reporting progress (server stopped mid-search) as failed.

    Judged by the last event, not by the status alone, so a search still running in another
    process (for example the command line) is left alone.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=max_idle_minutes)).isoformat(timespec="seconds")
    with connect() as c:
        stale = c.execute(
            "SELECT r.id FROM runs r WHERE r.status IN ('queued','running') AND "
            "COALESCE((SELECT MAX(ts) FROM run_events WHERE run_id=r.id), r.created_at) < ?", (cutoff,)
        ).fetchall()
        for row in stale:
            c.execute("UPDATE runs SET status='failed', error=?, finished_at=? WHERE id=?",
                      ("This search was interrupted: no progress for over "
                       f"{max_idle_minutes} minutes, usually because the server was stopped.", now(), row["id"]))
    return len(stale)


def list_runs(limit: int = 30) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT id, order_text, status, created_at, finished_at FROM runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_run(run_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    return dict(row) if row else None


def set_status(run_id: int, status: str, error: str | None = None) -> None:
    finished = now() if status in ("done", "failed") else None
    with connect() as c:
        c.execute("UPDATE runs SET status=?, error=?, finished_at=COALESCE(?, finished_at) WHERE id=?",
                  (status, error, finished, run_id))


def load_meta(run_id: int) -> dict:
    run = get_run(run_id)
    return json.loads(run["order_json"] or "{}") if run else {}


def save_meta(run_id: int, **kv) -> None:
    meta = load_meta(run_id)
    meta.update(kv)
    with connect() as c:
        c.execute("UPDATE runs SET order_json=? WHERE id=?", (json.dumps(meta), run_id))


def events(run_id: int) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT ts, node, message FROM run_events WHERE run_id=? ORDER BY id", (run_id,)).fetchall()
    return [dict(r) for r in rows]
