"""Minimal human-review UI (stdlib http.server). Approve/reject proposals;
decisions persist + audit-logged. Approved items feed `apply` (dry-run)."""
import html, json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs
from . import store

def make_handler(db_path):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            db = store.connect(db_path)
            rows = db.execute("SELECT * FROM proposals ORDER BY status, kind").fetchall()
            items = []
            for r in rows:
                p = json.loads(r["data"]); s, c = p.get("scraped"), p.get("crm")
                items.append(f"""<div class=card><b>{html.escape(p['kind'])}</b>
                  score={p['score']} status={r['status']}<br>
                  scraped: {html.escape(s['name']+' · '+s['city']+', '+s['state']) if s else '—'}<br>
                  crm: {html.escape(c['name']+' · '+c['city']+', '+c['state']+' · parent='+c.get('parent_company','')) if c else '—'}<br>
                  <pre style="white-space:pre-wrap">{html.escape(json.dumps(p,indent=2))}</pre>
                  {'' if r['status']!='pending' else f'''<form method=post>
                    <input type=hidden name=key value="{html.escape(r['key'])}">
                    <button name=status value=approved>Approve</button>
                    <button name=status value=rejected>Reject</button></form>'''}
                  </div>""")
            body = ("<meta charset=utf-8><title>Facility ownership review</title>"
                    "<style>body{font-family:system-ui;margin:2rem}.card{border:1px solid #ccc;"
                    "border-radius:8px;padding:1rem;margin:.5rem 0}</style>"
                    f"<h1>Review queue ({len(rows)})</h1>" + "".join(items or ["<p>Empty.</p>"]))
            self._send(body)
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            form = parse_qs(self.rfile.read(n).decode())
            with store.connect(db_path) as db:
                try:
                    store.decide(db, form["key"][0], form["status"][0])
                except (ValueError, KeyError):
                    self.send_error(400, "Invalid decision")
                    return
                if form["status"][0]=="approved":
                    from .crm_client import apply_approved
                    result = apply_approved(db, dry_run=False)
                    self._send("<pre>"+html.escape(json.dumps(result,indent=2))+"</pre><a href='/'>Back to review</a>")
                    return
            self.send_response(303); self.send_header("Location","/"); self.end_headers()
        def _send(self, body):
            b = body.encode(); self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b))); self.end_headers()
            self.wfile.write(b)
    return H

def serve(db_path="data/state.db", port=8765):
    print(f"review UI http://127.0.0.1:{port}")
    HTTPServer(("127.0.0.1", port), make_handler(db_path)).serve_forever()
