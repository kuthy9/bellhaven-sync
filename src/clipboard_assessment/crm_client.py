"""Authenticated CRM access and execution of approved proposals."""

import json
import os
import urllib.parse
import urllib.request

BASE = "https://analyst-assessment-production.up.railway.app/api/v1"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("Unexpected API redirect")


def request(method, path, body=None, params=None):
    token = os.environ["BELLHAVEN_API_TOKEN"]
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as response:
        return json.loads(response.read() or b"{}")


def all_accounts():
    accounts, seen = [], set()
    for page in range(1, 1000):
        result = request("GET", "/accounts", params={"page": page, "page_size": 50})
        batch = (
            result
            if isinstance(result, list)
            else next(
                (
                    result[k]
                    for k in ("items", "results", "data")
                    if isinstance(result.get(k), list)
                ),
                None,
            )
        )
        if batch is None:
            raise ValueError("Unrecognized accounts response")
        for account in batch:
            key = account["account_id"]
            if key in seen:
                raise ValueError("Repeated account in pagination")
            seen.add(key)
            accounts.append(account)
        if len(batch) < 50:
            return accounts
    raise ValueError("Pagination limit exceeded")


def requires_chow(account):
    return float(account["lifetime_revenue"]) > 0 and float(account["outstanding_ar"]) > 0


def apply_approved(db, dry_run=True, proposal_key=None):
    from . import store

    query = "SELECT key,data FROM proposals WHERE status='approved'"
    params = ()
    if proposal_key:
        query += " AND key=?"
        params = (proposal_key,)
    rows = db.execute(query + " ORDER BY created", params).fetchall()
    results = []
    for row in rows:
        proposal = json.loads(row["data"])
        action = proposal.get("action")
        if not action:
            results.append(
                {"key": row["key"], "result": "blocked: legacy proposal has no explicit action"}
            )
            continue
        if dry_run:
            results.append({"key": row["key"], "action": action})
            continue
        try:
            execute(action)
        except (OSError, ValueError, KeyError, RuntimeError, TypeError, StopIteration) as exc:
            results.append({"key": row["key"], "result": "blocked", "error": str(exc)})
            continue
        db.execute(
            "UPDATE proposals SET status='applied' WHERE key=? AND status='approved'", (row["key"],)
        )
        db.execute(
            "INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)",
            (store.now(), "executor", "applied", row["key"]),
        )
        db.commit()
        results.append({"key": row["key"], "result": "applied"})
    return results


def execute(action):
    accounts = all_accounts()
    by_id = {a["account_id"]: a for a in accounts}
    kind = action["type"]
    fields = action["fields"]

    def patch(account, changes):
        diff = {k: v for k, v in changes.items() if account.get(k) != v}
        if diff:
            request("PATCH", "/accounts/" + str(account["account_id"]), diff)

    def create():
        keys = ("billing_street", "billing_city", "billing_state", "parent_id")
        matches = [a for a in accounts if all(a.get(k) == fields.get(k) for k in keys)]
        if len(matches) > 1:
            raise ValueError("Multiple existing target accounts")
        if matches:
            if matches[0].get("duplicate_of_account") or matches[0].get("chow_current_account"):
                raise ValueError("Target is no longer current")
            if any(matches[0].get(k) != v for k, v in fields.items()):
                raise ValueError("Existing target differs from approved fields")
            return matches[0]["account_id"]
        result = request("POST", "/accounts", fields)
        result = result.get("account") or result.get("item") or result.get("data") or result
        if not result.get("account_id"):
            raise ValueError("Missing created account ID")
        return result["account_id"]

    if kind == "create":
        create()
        return
    account = by_id[action["account_id"]]
    if kind == "patch" and fields and all(account.get(k) == v for k, v in fields.items()):
        return
    if kind == "chow" and account.get("chow_current_account"):
        target = by_id[account["chow_current_account"]]
        if all(target.get(k) == v for k, v in fields.items()):
            return
        raise ValueError("Existing CHOW link differs from approved target")
    for key, value in action["before"].items():
        if account.get(key) != value:
            raise ValueError("Account changed since review: " + key)
    if kind == "chow":
        if not requires_chow(account) or account.get("parent_id") == fields.get("parent_id"):
            raise ValueError("CHOW eligibility changed; review again")
        new_id = create()
        current = next(a for a in all_accounts() if a["account_id"] == account["account_id"])
        if current.get("chow_current_account") == new_id:
            return
        if any(current.get(k) != v for k, v in action["before"].items()) or current.get(
            "chow_current_account"
        ):
            raise ValueError("Old account changed during CHOW")
        patch(current, {"chow_current_account": new_id})
    elif kind == "patch":
        if (
            "parent_id" in fields
            and fields["parent_id"] != account.get("parent_id")
            and requires_chow(account)
        ):
            raise ValueError("CHOW required; direct re-parent blocked")
        patch(account, fields)
    else:
        raise ValueError("Unknown action")
