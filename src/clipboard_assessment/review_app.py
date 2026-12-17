"""Local approve/reject screen for the review queue."""

import html
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from . import store


def esc(value):
    if value in (None, ""):
        value = "—"
    return html.escape(str(value))


def change_table(proposal):
    action = proposal.get("action") or {}
    before = action.get("before", {})
    rows = []
    for field, new_value in action.get("fields", {}).items():
        old_value = before.get(field)
        if action.get("type") == "create" or old_value != new_value:
            rows.append(
                f"<tr><th>{esc(field.replace('_', ' '))}</th>"
                f"<td>{esc(old_value)}</td><td>{esc(new_value)}</td></tr>"
            )
    if not rows:
        rows.append("<tr><td colspan=3>No fields to change.</td></tr>")
    return "".join(rows)


def candidate_options(proposal):
    options = []
    for item in proposal["evidence"]["candidates"]:
        key = item["account_id"]
        action = proposal["choices"].get(key)
        if not action:
            continue
        label = (
            "Create and link (CHOW)"
            if action["type"] == "chow"
            else "Update"
            if action["fields"]
            else "Confirm match only"
        )
        options.append(f"""<label><input type=radio name=candidate required value="{esc(key)}">
          <b>{esc(item["name"])}</b> · {esc(key)} · {esc(item.get("parent_name") or item.get("parent_id"))}<br>
          {esc(item.get("billing_street"))}, {esc(item.get("billing_city"))} · {esc(item.get("phone"))}<br>
          Revenue {esc(item.get("lifetime_revenue"))} · Open AR {esc(item.get("outstanding_ar"))} · {label}</label>
          <table><tr><th>Field</th><th>Current CRM</th><th>Proposed</th></tr>
          {change_table({"action": action})}</table>""")
    return "".join(options)


def make_handler(db_path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            with store.connect(db_path) as db:
                rows = db.execute(
                    "SELECT * FROM proposals "
                    "ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created DESC"
                ).fetchall()

            cards = []
            for row in rows:
                proposal = json.loads(row["data"])
                website = proposal.get("scraped") or {}
                crm = proposal.get("crm") or {}
                action = proposal.get("action")
                name = website.get("name") or crm.get("name") or "Unknown account"
                reason = proposal.get("evidence", {}).get("reason")
                evidence = reason or f"Match score: {proposal.get('score', 0):.2f}"

                choices = proposal.get("choices")
                buttons = ""
                context = (
                    f"""<p>Website · {esc(website.get("address"))}, {esc(website.get("city"))} {esc(website.get("state"))} · {esc(website.get("phone"))}</p>"""
                    if website
                    else ""
                )
                if website.get("source_url", "").startswith("https://"):
                    context += f'<a target="_blank" rel="noreferrer" href="{esc(website["source_url"])}">Check listing</a>'
                if crm and not choices:
                    context += f"<p>CRM · {esc(crm.get('name'))} · {esc(crm.get('crm_id'))} · {esc(crm.get('address'))}, {esc(crm.get('city'))}</p>"
                if proposal.get("selected"):
                    context += f"<p>Selected account {esc(proposal['selected'])}</p>"
                if action and "parent_id" in action["fields"]:
                    before = action.get("before", {})
                    if before:
                        context += f"<p>Revenue {esc(before.get('lifetime_revenue'))} · Open AR {esc(before.get('outstanding_ar'))}</p>"
                table = (
                    f"<table><tr><th>Field</th><th>Current CRM</th><th>Proposed</th></tr>{change_table(proposal)}</table>"
                    if action
                    else ""
                )
                if row["status"] == "pending":
                    approve = (
                        '<button class="approve" name="status" value="approved">Approve and apply</button>'
                        if action or choices
                        else ""
                    )
                    buttons = f"""<form method="post">
                      <input type="hidden" name="key" value="{esc(row["key"])}">
                      {candidate_options(proposal) if choices else ""}
                      {approve}<button formnovalidate class="reject" name="status" value="rejected">Reject</button>
                    </form>"""

                chow_note = ""
                if action and action.get("type") == "chow":
                    chow_note = (
                        "<p class=warning><b>CHOW:</b> create a new account and link the old one; "
                        "do not move its financial history.</p>"
                    )

                cards.append(f"""<article>
                  <p class=meta>{esc(row["status"])} · {esc(proposal["kind"].replace("_", " "))}</p>
                  <h2>{esc(name)}</h2><p>{esc(evidence)}</p>{chow_note}
                  {context}{table}{buttons}
                  <details><summary>Raw proposal</summary><pre>{esc(json.dumps(proposal, indent=2))}</pre></details>
                </article>""")

            body = f"""<!doctype html><meta charset=utf-8>
              <meta name=viewport content="width=device-width,initial-scale=1">
              <title>Bellhaven review queue</title><style>
              body{{max-width:960px;margin:40px auto;padding:0 18px;background:#f5f7f6;color:#17211f;font:15px/1.5 system-ui}}
              article{{background:white;border:1px solid #d9e1de;border-radius:10px;padding:20px;margin:14px 0}}
              h1,h2{{margin:0 0 8px}} .meta{{color:#66736f;text-transform:uppercase;font-size:12px}}
              table{{width:100%;border-collapse:collapse;margin:16px 0}} th,td{{text-align:left;border-bottom:1px solid #ddd;padding:8px}}
              button{{border:0;border-radius:6px;padding:9px 13px;margin-right:8px;font-weight:600}} .approve{{background:#176b52;color:white}}
              .reject{{background:#f3e7e7;color:#8a3030}} .warning{{background:#fff4d6;padding:10px}} pre{{white-space:pre-wrap}}
              </style><h1>Bellhaven review queue</h1><p>{sum(r["status"] == "pending" for r in rows)} pending · {sum(r["status"] == "applied" for r in rows)} applied · {sum(r["status"] == "rejected" for r in rows)} rejected</p>{"".join(cards) or "<p>Nothing to review.</p>"}"""
            self.send_html(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            form = parse_qs(self.rfile.read(length).decode())
            try:
                key = form["key"][0]
                decision = form["status"][0]
                with store.connect(db_path) as db:
                    store.decide(db, key, decision, candidate=form.get("candidate", [None])[0])
                    if decision == "approved":
                        from .crm_client import apply_approved

                        result = apply_approved(db, dry_run=False, proposal_key=key)
                        self.send_html(
                            f"<meta charset=utf-8><pre>{esc(json.dumps(result, indent=2))}</pre>"
                            "<a href='/'>Back to review</a>"
                        )
                        return
            except (ValueError, KeyError, IndexError):
                self.send_error(400, "Invalid decision")
                return

            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

        def send_html(self, body):
            payload = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return Handler


def serve(db_path="data/state.db", port=8765):
    print(f"review UI http://127.0.0.1:{port}")
    HTTPServer(("127.0.0.1", port), make_handler(db_path)).serve_forever()
