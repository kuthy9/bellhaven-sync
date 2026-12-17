"""Local recording session. Restart to reload the sample accounts."""

import json
import tempfile
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from clipboard_assessment import crm_client, planner, review_app, store
from clipboard_assessment.models import Facility


def main():
    data = json.loads(Path(__file__).with_name("dataset.json").read_text())
    sites = [Facility(**row) for row in data["website"]]
    accounts = {row["account_id"]: row for row in data["accounts"]}

    def local_request(method, path, body=None, params=None):
        if method == "GET" and path == "/accounts":
            return list(accounts.values())
        if method == "POST" and path == "/accounts":
            key = f"NEW-{len(accounts)}"
            accounts[key] = dict(body, account_id=key, lifetime_revenue=0, outstanding_ar=0)
            return accounts[key]
        if method == "PATCH" and path.startswith("/accounts/"):
            row = accounts[path.split("/")[-1]]
            row.update(body)
            return row
        raise ValueError("Unsupported demo request")

    with (
        tempfile.TemporaryDirectory() as folder,
        patch.object(crm_client, "request", local_request),
    ):
        db_path = str(Path(folder) / "demo.db")
        with store.connect(db_path) as db:
            store.refresh_queue(db, planner.plan(sites, crm_client.all_accounts()))

        class DemoHandler(review_app.make_handler(db_path)):
            def do_GET(self):
                if self.path != "/accounts":
                    return super().do_GET()
                rows = "".join(
                    "<tr>"
                    + "".join(
                        f"<td>{review_app.esc(row.get(k))}</td>"
                        for k in (
                            "account_id",
                            "name",
                            "parent_id",
                            "phone",
                            "outstanding_ar",
                            "chow_current_account",
                        )
                    )
                    + "</tr>"
                    for row in accounts.values()
                )
                self.send_html(f"""<meta charset=utf-8><style>body{{font:16px system-ui;margin:3em}}
                    td,th{{padding:12px;text-align:left;border-bottom:1px solid #ddd}}</style>
                    <h1>Sample accounts</h1><table><tr><th>ID</th><th>Name</th><th>Parent</th>
                    <th>Phone</th><th>Open AR</th><th>Current account</th></tr>{rows}</table>""")

            def send_html(self, body):
                banner = """<nav style="background:#fff4d6;padding:12px;font:16px system-ui">
                    Offline demo · Sample data only &nbsp; <a href="/">Review</a> ·
                    <a href="/accounts">Sample accounts</a></nav>"""
                super().send_html(
                    body.replace("<meta charset=utf-8>", "<meta charset=utf-8>" + banner, 1)
                )

        print("Offline demo at http://127.0.0.1:8766")
        with HTTPServer(("127.0.0.1", 8766), DemoHandler) as server:
            server.serve_forever()


if __name__ == "__main__":
    main()
