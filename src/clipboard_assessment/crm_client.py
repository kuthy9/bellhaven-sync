"""CRM API client — STUB until workspace instructions are provided.
Refuses to write: no guessed endpoints, no token in code.
Fill in from workspace spec: base URL, auth header, list/update endpoints,
idempotency-key support. Token via env CLIPBOARD_API_TOKEN only."""
import os

class SpecMissing(RuntimeError): pass

def _token():
    t = os.environ.get("CLIPBOARD_API_TOKEN")
    if not t: raise SpecMissing("CLIPBOARD_API_TOKEN not set (see README)")
    return t

def list_facilities():
    _token(); raise SpecMissing("CRM list endpoint unknown — need workspace instructions")

def apply_approved(db, dry_run=True):
    rows = db.execute("SELECT key,kind,data FROM proposals WHERE status='approved'").fetchall()
    plan = [{"key": r[0], "kind": r[1]} for r in rows]
    if dry_run:
        return {"dry_run": True, "would_apply": plan}
    _token(); raise SpecMissing("CRM write endpoint unknown — need workspace instructions; nothing sent")
