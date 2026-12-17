"""Local approve/reject screen for the review queue."""

import html
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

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
                f"<tr><th>{esc(field.replace('_', ' ').capitalize())}</th>"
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


def queue(rows, selected):
    links = []
    detail = "<h1>Nothing to review</h1>"
    pending = sum(row["status"] == "pending" for row in rows)
    if rows and selected not in {row["key"] for row in rows}:
        selected = rows[0]["key"]
    for row in rows:
        p = json.loads(row["data"])
        site, crm = p.get("scraped") or {}, p.get("crm") or {}
        name = esc(site.get("name") or crm.get("name"))
        kind = {
            "ambiguous": "Multiple matches",
            "fix_needed": "Field update",
            "crm_only": "Missing listing",
        }.get(p["kind"], p["kind"].replace("_", " ").capitalize())
        status = row["status"]
        key = esc(row["key"])
        active = selected == row["key"]
        subtitle = kind if status == "pending" else status.capitalize()
        links.append(f"""<a class="entry {status}" aria-current="{str(active).lower()}" href="/?item={key}#detail">
            <i></i><span><b>{name}</b><small>{esc(subtitle)}</small></span><em>›</em></a>""")
        if active:
            detail = render_detail(p, name, kind, status, key, site, crm)
    return f"""<main><aside><div class="title">Review queue <small>{pending} pending</small></div>
        <div class="list">{"".join(links)}</div>
        <div class="counts">{sum(r["status"] == "applied" for r in rows)} applied &nbsp; · &nbsp; {sum(r["status"] == "rejected" for r in rows)} rejected</div>
        </aside><article id="detail">{detail}</article></main>"""


def render_detail(p, name, kind, status, key, site, crm):
    action = p.get("action") or {}
    before = action.get("before", {})
    choices = p.get("choices")
    evidence = p["evidence"]
    reason = evidence.get("reason") or f"Match score {p['score']:.2f}"
    location = site or crm
    source = site.get("source_url", "")
    link = (
        f'<a href="{esc(source)}" target="_blank" rel="noreferrer">Website ↗</a>'
        if source.startswith("https://")
        else ""
    )
    context = ""
    if crm and not choices:
        context = f"""<p>CRM &nbsp; {esc(crm.get("name"))} · {esc(crm.get("crm_id"))} · {esc(crm.get("address"))}, {esc(crm.get("city"))}</p>"""
    if p.get("selected"):
        context = f"<p>Selected account {esc(p['selected'])}</p>"
    note = ""
    if before and "parent_id" in action["fields"]:
        note = f"""<div class="note"><b>Revenue ${float(before["lifetime_revenue"]):,.2f} &nbsp; · &nbsp; Open AR ${float(before["outstanding_ar"]):,.2f}</b></div>"""
        if action["type"] == "chow":
            note = note.replace(
                "<b>",
                "<strong>Change of ownership (CHOW)</strong><br>Create a new account and link it to the old one. Billing history stays with the original account.<p><b>",
            ).replace("</b>", "</b></p>")
    table = ""
    if action:
        table = f"""<table><tr><th>Field</th><th>Current CRM</th><th>Proposed</th></tr>{change_table(p)}</table>"""
    buttons = ""
    if status == "pending":
        approve = (
            "<button name=status value=approved>✓ &nbsp; Approve and apply</button>"
            if action or choices
            else ""
        )
        buttons = f"""<form method=post action="/">
            <input type=hidden name=key value="{key}">
            {candidate_options(p) if choices else ""}
            <footer>{approve}<button class=reject formnovalidate name=status value=rejected>Reject</button></footer></form>"""
    return f"""<div class="meta">{esc(kind)} &nbsp; / &nbsp; {esc(status)} <span>{esc(reason)}</span></div>
        <h1>{name}</h1><p>{esc(location.get("address"))}, {esc(location.get("city"))} {esc(location.get("state"))} &nbsp; · &nbsp; {esc(location.get("phone"))} &nbsp; {link}</p>
        {context}{note}{table}{buttons}
        <details><summary>Technical details</summary><pre>{esc(json.dumps(p, indent=2))}</pre></details>"""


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

            selected = parse_qs(urlsplit(self.path).query).get("item", [""])[0]
            self.send_html(queue(rows, selected))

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
                        if not result or result[0].get("result") != "applied":
                            self.send_html(
                                f"<article><h1>Update blocked</h1><pre>{esc(json.dumps(result, indent=2))}</pre><a href='/'>Back to review</a></article>"
                            )
                            return
            except (ValueError, KeyError, IndexError):
                self.send_error(400, "Invalid decision")
                return

            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

        demo = False

        def send_html(self, body):
            style = Path(__file__).with_name("review.css").read_text()
            nav = (
                '<a href="/accounts">Sample accounts</a><small>Offline demo</small>'
                if self.demo
                else "<small>Live CRM</small>"
            )
            payload = f"""<!doctype html><html lang=en><meta charset=utf-8>
            <meta name=viewport content="width=device-width,initial-scale=1">
            <title>Bellhaven · Review</title><style>{style}</style>
            <header><nav><a class=brand href="/"><svg width="30" height="32" viewBox="0 0 30 32" fill="none" stroke="#b65635" stroke-width="2.5">
            <path d="M2 29V16a13 13 0 0 1 26 0v13M7 29V16a8 8 0 0 1 16 0v13M12 29V16a3 3 0 0 1 6 0v13"/></svg>Bellhaven</a>
            <a href="/">Review</a>{nav}</nav></header>{body}</html>""".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return Handler


def serve(db_path="data/state.db", port=8765):
    print(f"review UI http://127.0.0.1:{port}")
    HTTPServer(("127.0.0.1", port), make_handler(db_path)).serve_forever()
