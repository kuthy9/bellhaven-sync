"""Build review proposals from the website and CRM snapshots."""

import hashlib
import json

from .crm_client import requires_chow
from .matching import score
from .models import Facility, address_key, norm_phone, norm_text


def care_type_for(offerings):
    if "Short-Term Rehabilitation & Nursing" in offerings:
        return "Skilled Nursing"
    if "Assisted Living" in offerings:
        return "Assisted Living"
    if "Memory Support" in offerings:
        return "Memory Care"
    return ""


def fields_that_changed(account, desired):
    """Skip differences that are only formatting."""
    changed = {}
    for field, value in desired.items():
        if not value:
            continue
        current = account.get(field)
        if field == "billing_street":
            same = address_key(current or "") == address_key(value)
        elif field == "billing_city":
            same = norm_text(current or "") == norm_text(value)
        elif field == "phone":
            same = norm_phone(current or "") == norm_phone(value)
        elif field == "care_type":
            same = norm_text(current or "") == norm_text(value)
        else:
            same = current == value
        if not same:
            changed[field] = value
    return changed


def plan(facilities, accounts):
    parents = [
        account
        for account in accounts
        if norm_text(account.get("name", ""))
        in ("bellhaven senior living", "bellhaven senior living parent account")
        and not account.get("parent_id")
        and account.get("status") != "Inactive"
    ]
    if len(parents) != 1:
        raise ValueError("Expected exactly one Bellhaven parent")
    parent_id = parents[0]["account_id"]

    candidates = [
        account
        for account in accounts
        if account["account_id"] != parent_id
        and not account.get("duplicate_of_account")
        and not account.get("chow_current_account")
        and account.get("status") != "Inactive"
    ]

    def as_facility(account):
        return Facility(
            slug="",
            name=account["name"],
            address=account.get("billing_street") or "",
            city=account.get("billing_city") or "",
            state=account.get("billing_state") or "",
            zip=account.get("billing_zip") or "",
            phone=account.get("phone") or "",
            crm_id=account["account_id"],
        )

    proposals, used, protected = [], set(), set()

    def emit(kind, website, account, action, evidence):
        proposal = {
            "kind": kind,
            "score": evidence.get("score", 0),
            "evidence": evidence,
            "scraped": website.to_dict() if website else None,
            "crm": as_facility(account).to_dict() if account else None,
            "action": action,
        }
        identity = {
            "kind": kind,
            "website_slug": website.slug if website else None,
            "account_id": account["account_id"] if account else None,
            "action": action,
        }
        if evidence.get("candidates"):
            choices = {
                item["account_id"]: action_for(item, desired)
                for item in evidence["candidates"]
                if item["account_id"] not in used
            }
            proposal["choices"] = choices
            identity["choices"] = choices
            identity["account_id"] = None
        if action is None:
            identity["reason"] = evidence.get("reason")
            identity["candidate_ids"] = sorted(
                item["account_id"] for item in evidence.get("candidates", [])
            )
        proposal["key"] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        proposals.append(proposal)

    def change(account, fields, action_type="patch"):
        checked = set(fields) | {
            "billing_street",
            "billing_city",
            "billing_state",
            "status",
            "duplicate_of_account",
            "parent_id",
            "lifetime_revenue",
            "outstanding_ar",
            "chow_current_account",
        }
        return {
            "type": action_type,
            "account_id": account["account_id"],
            "before": {field: account.get(field) for field in checked},
            "fields": fields,
        }

    def action_for(account, desired):
        changes = fields_that_changed(account, desired)
        if "parent_id" in changes and requires_chow(account):
            return change(account, desired, "chow")
        return change(account, changes)

    for website in facilities:
        ranked = sorted(
            ((score(website, as_facility(account))[0], account) for account in candidates),
            key=lambda item: -item[0],
        )
        plausible = [(value, account) for value, account in ranked if value >= 0.70]
        protected.update(account["account_id"] for _, account in plausible)
        exact = [
            account
            for _, account in plausible
            if address_key(website.address)
            and address_key(website.address) == address_key(account.get("billing_street") or "")
            and norm_text(website.city) == norm_text(account.get("billing_city") or "")
            and website.state.upper() == (account.get("billing_state") or "").upper()
        ]
        desired = {
            "name": website.name,
            "billing_street": website.address,
            "billing_city": website.city,
            "billing_state": website.state,
            "billing_zip": website.zip,
            "phone": website.phone,
            "care_type": care_type_for(website.care_offerings),
            "parent_id": parent_id,
            "status": "Active",
        }

        if not plausible:
            inactive_at_address = any(
                address_key(website.address) == address_key(a.get("billing_street") or "")
                and norm_text(website.city) == norm_text(a.get("billing_city") or "")
                for a in accounts
                if a.get("status") == "Inactive"
            )
            if inactive_at_address:
                emit(
                    "ambiguous",
                    website,
                    None,
                    None,
                    {"reason": "Inactive account at the same address"},
                )
            else:
                emit(
                    "new_facility",
                    website,
                    None,
                    {"type": "create", "fields": desired},
                    {"reason": "No plausible active account"},
                )
            continue

        best, account = plausible[0]
        if len(exact) > 1:
            preferred = [
                item
                for item in exact
                if item.get("parent_id") == parent_id
                and norm_phone(website.phone)
                and norm_phone(item.get("phone")) == norm_phone(website.phone)
            ]
            if len(preferred) != 1:
                emit("ambiguous", website, account, None, {"score": best, "candidates": exact})
                continue
            account = preferred[0]
        elif len(exact) == 1:
            account = exact[0]
        elif best < 0.92 or (len(plausible) > 1 and best - plausible[1][0] < 0.05):
            emit(
                "ambiguous",
                website,
                account,
                None,
                {"score": best, "candidates": [item for _, item in plausible]},
            )
            continue

        if account["account_id"] in used:
            emit(
                "ambiguous",
                website,
                account,
                None,
                {"score": best, "reason": "Account already matched"},
            )
            continue
        used.add(account["account_id"])

        action = action_for(account, desired)
        if action["fields"]:
            emit(
                "ownership_change" if "parent_id" in action["fields"] else "fix_needed",
                website,
                account,
                action,
                {"score": best, "website": website.source_url, "crm": account},
            )

        for duplicate in exact:
            if duplicate["account_id"] == account["account_id"]:
                continue
            if float(duplicate["lifetime_revenue"]) or float(duplicate["outstanding_ar"]):
                emit(
                    "ambiguous",
                    website,
                    duplicate,
                    None,
                    {"reason": "Same address with billing history"},
                )
            else:
                emit(
                    "duplicate",
                    website,
                    duplicate,
                    change(
                        duplicate,
                        {
                            "status": "Inactive",
                            "duplicate_of_account": account["account_id"],
                            "note": "Duplicate at the same address; the surviving account matches the website.",
                        },
                    ),
                    {"score": 1, "survivor": account},
                )

    for account in candidates:
        if (
            account.get("parent_id") == parent_id
            and account["account_id"] not in protected
            and account["account_id"] not in used
            and account.get("status") != "Needs Review"
        ):
            emit(
                "crm_only",
                None,
                account,
                change(
                    account,
                    {
                        "status": "Needs Review",
                        "note": "Not found in the current website directory; verify ownership or closure.",
                    },
                ),
                {"reason": "Absent from the current directory"},
            )

    return proposals
