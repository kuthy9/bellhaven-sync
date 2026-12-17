"""SQLite storage for snapshots, proposals, decisions, and the audit log."""

import datetime
import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS facilities(
 slug TEXT PRIMARY KEY, content_hash TEXT, data TEXT, first_seen TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS proposals(
 key TEXT PRIMARY KEY, kind TEXT, data TEXT, status TEXT DEFAULT 'pending',
 created TEXT, decided_by TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS audit(
 id INTEGER PRIMARY KEY, ts TEXT, actor TEXT, action TEXT, detail TEXT);
"""


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def connect(path="data/state.db"):
    import os

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def upsert_facilities(db, facilities) -> dict:
    new = changed = same = 0
    for f in facilities:
        row = db.execute("SELECT content_hash FROM facilities WHERE slug=?", (f.slug,)).fetchone()
        if row is None:
            new += 1
        elif row[0] != f.content_hash:
            changed += 1
        else:
            same += 1
        db.execute(
            """INSERT INTO facilities VALUES(?,?,?,?,?)
          ON CONFLICT(slug) DO UPDATE SET content_hash=excluded.content_hash,
          data=excluded.data, last_seen=excluded.last_seen""",
            (f.slug, f.content_hash, json.dumps(f.to_dict()), now(), now()),
        )
    db.commit()
    return {"new": new, "changed": changed, "unchanged": same}


def add_proposals(db, proposals) -> int:
    added = 0
    for p in proposals:
        if p["kind"] == "match":
            continue
        cur = db.execute(
            "INSERT OR IGNORE INTO proposals(key,kind,data,created) VALUES(?,?,?,?)",
            (p["key"], p["kind"], json.dumps(p), now()),
        )
        added += cur.rowcount
    db.commit()
    return added


def refresh_queue(db, proposals):
    current = {p["key"] for p in proposals}
    with db:
        db.execute("BEGIN IMMEDIATE")
        for (key,) in db.execute("SELECT key FROM proposals WHERE status='pending'").fetchall():
            if key not in current:
                db.execute("UPDATE proposals SET status='expired' WHERE key=?", (key,))
                db.execute(
                    "INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)",
                    (now(), "plan", "expired", key),
                )
        restored = 0
        for p in proposals:
            restored += db.execute(
                "UPDATE proposals SET status='pending',data=?,created=? WHERE key=? AND status='expired'",
                (json.dumps(p), now(), p["key"]),
            ).rowcount
        return restored + add_proposals(db, proposals)


def decide(db, key, status, actor="reviewer", candidate=None):
    if status not in ("approved", "rejected"):
        raise ValueError("Invalid decision")
    row = db.execute("SELECT data,status FROM proposals WHERE key=?", (key,)).fetchone()
    if not row or row["status"] != "pending":
        raise ValueError("Proposal is not pending")
    proposal = json.loads(row["data"])
    if status == "approved" and proposal.get("choices"):
        choice = proposal["choices"].get(candidate)
        if not choice:
            raise ValueError("Select a candidate")
        proposal["action"] = choice
        proposal["selected"] = candidate
    if status == "approved" and not proposal.get("action"):
        raise ValueError("Proposal has no executable action")
    cur = db.execute(
        "UPDATE proposals SET data=?,status=?,decided_by=?,decided_at=? WHERE key=? AND status='pending'",
        (json.dumps(proposal), status, actor, now(), key),
    )
    if cur.rowcount != 1:
        raise ValueError("Proposal already decided")
    db.execute(
        "INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)", (now(), actor, status, key)
    )
    db.commit()
