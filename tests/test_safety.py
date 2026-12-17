import unittest
from unittest.mock import patch

from clipboard_assessment import crm_client, store
from clipboard_assessment.models import Facility, address_key
from clipboard_assessment.planner import care_type_for, fields_that_changed, plan


class SafetyTests(unittest.TestCase):
    def test_planner_finds_labeled_parent_account(self):
        accounts = [
            {
                "account_id": "parent",
                "name": "Bellhaven Senior Living (Parent Account)",
                "parent_id": "",
                "status": "Active",
            }
        ]
        self.assertEqual(plan([], accounts), [])

    def test_proposal_key_ignores_unrelated_crm_metadata(self):
        website = Facility(
            slug="bellhaven-of-example",
            name="Bellhaven of Example",
            address="10 Main Street",
            city="Example",
            state="OH",
            zip="43000",
            phone="555-010-0200",
            care_offerings=["Assisted Living"],
        )
        parent = {
            "account_id": "parent",
            "name": "Bellhaven Senior Living (Parent Account)",
            "parent_id": "",
            "status": "Active",
        }
        account = {
            "account_id": "facility",
            "name": "Bellhaven of Example",
            "billing_street": "10 Main St",
            "billing_city": "Example",
            "billing_state": "OH",
            "billing_zip": "43000",
            "phone": "555-999-9999",
            "care_type": "Assisted Living",
            "parent_id": "parent",
            "status": "Active",
            "lifetime_revenue": 0,
            "outstanding_ar": 0,
            "chow_current_account": "",
            "updated_at": "yesterday",
        }
        first = plan([website], [parent, account])[0]["key"]
        account["updated_at"] = "today"
        account["note"] = "Unrelated edit"
        second = plan([website], [parent, account])[0]["key"]
        self.assertEqual(first, second)

    def test_chow_matrix(self):
        for revenue, ar, expected in [
            (0, 0, False),
            (100, 0, False),
            (0, 100, False),
            (100, 100, True),
        ]:
            self.assertEqual(
                crm_client.requires_chow({"lifetime_revenue": revenue, "outstanding_ar": ar}),
                expected,
            )

    def test_address(self):
        self.assertEqual(address_key("120 North Main Street"), address_key("120 N Main St"))
        self.assertEqual(
            address_key("1250 Northwest Franklin Street"), address_key("1250 NW Franklin St")
        )
        self.assertNotEqual(
            address_key("120 North Main Street"), address_key("120 North Oak Street")
        )

    def test_semantic_field_comparison(self):
        account = {
            "billing_street": "1125 Logan Boulevard",
            "billing_city": "ALTOONA",
            "phone": "517-573-9493",
            "care_type": "Skilled Nursing",
        }
        desired = {
            "billing_street": "1125 Logan Blvd",
            "billing_city": "Altoona",
            "phone": "(517) 573-9493",
            "care_type": care_type_for(["Short-Term Rehabilitation & Nursing"]),
        }
        self.assertEqual(fields_that_changed(account, desired), {})

    def test_approval_gate(self):
        db = store.connect(":memory:")
        proposals = [
            {"key": k, "kind": "fix_needed", "action": {"type": "patch"}}
            for k in ("pending", "rejected", "approved")
        ]
        store.add_proposals(db, proposals)
        store.decide(db, "rejected", "rejected")
        store.decide(db, "approved", "approved")
        with patch.object(crm_client, "execute") as execute:
            crm_client.apply_approved(db)
            execute.assert_not_called()
            crm_client.apply_approved(db, dry_run=False)
            execute.assert_called_once()
            crm_client.apply_approved(db, dry_run=False)
            execute.assert_called_once()
        self.assertEqual(store.add_proposals(db, proposals), 0)

    def test_review_applies_only_the_selected_proposal(self):
        db = store.connect(":memory:")
        proposals = [
            {"key": key, "kind": "fix_needed", "action": {"type": "patch", "account_id": key}}
            for key in ("first", "second")
        ]
        store.add_proposals(db, proposals)
        store.decide(db, "first", "approved")
        store.decide(db, "second", "approved")
        with patch.object(crm_client, "execute") as execute:
            crm_client.apply_approved(db, dry_run=False, proposal_key="second")
        execute.assert_called_once_with(proposals[1]["action"])
        statuses = dict(db.execute("SELECT key, status FROM proposals"))
        self.assertEqual(statuses, {"first": "approved", "second": "applied"})

    def test_chow_preserves_old(self):
        old = {
            "account_id": "old",
            "parent_id": "previous",
            "lifetime_revenue": 100,
            "outstanding_ar": 10,
        }
        fields = {
            "name": "New",
            "parent_id": "correct",
            "billing_street": "10 Main",
            "billing_city": "Town",
            "billing_state": "OH",
        }
        with (
            patch.object(crm_client, "all_accounts", return_value=[old]),
            patch.object(crm_client, "request", side_effect=[{"account_id": "new"}, {}]) as request,
        ):
            crm_client.execute(
                {"type": "chow", "account_id": "old", "before": old, "fields": fields}
            )
            self.assertEqual(
                request.call_args_list[1].args,
                ("PATCH", "/accounts/old", {"chow_current_account": "new"}),
            )

    def test_direct_reparent_blocked(self):
        old = {
            "account_id": "old",
            "parent_id": "previous",
            "lifetime_revenue": 100,
            "outstanding_ar": 10,
        }
        with (
            patch.object(crm_client, "all_accounts", return_value=[old]),
            patch.object(crm_client, "request") as request,
        ):
            with self.assertRaises(ValueError):
                crm_client.execute(
                    {
                        "type": "patch",
                        "account_id": "old",
                        "before": old,
                        "fields": {"parent_id": "correct"},
                    }
                )
            request.assert_not_called()

    def test_refresh_only_expires_pending(self):
        db = store.connect(":memory:")
        items = [{"key": k, "kind": "fix_needed", "action": {"type": "patch"}} for k in ["a", "b"]]
        store.refresh_queue(db, items)
        store.decide(db, "a", "rejected")
        store.refresh_queue(db, [])
        with self.assertRaises(ValueError):
            store.decide(db, "b", "approved")
        self.assertEqual(store.refresh_queue(db, items), 1)
        self.assertEqual(
            dict(db.execute("SELECT key,status FROM proposals")), {"a": "rejected", "b": "pending"}
        )

    def test_select_candidate(self):
        import json

        site = Facility("one", "One", city="Town", state="OH", address="1 Main St")
        parent = {"account_id": "p", "name": "Bellhaven Senior Living"}
        accounts = [
            {
                "account_id": k,
                "name": "Old",
                "billing_city": "Town",
                "billing_state": "OH",
                "billing_street": "1 Main Street",
                "parent_id": "other",
                "lifetime_revenue": 50,
                "outstanding_ar": ar,
            }
            for k, ar in [("a", 0), ("b", 20)]
        ]
        (proposal,) = plan([site], [parent, *accounts])
        db = store.connect(":memory:")
        store.refresh_queue(db, [proposal])
        for invalid in [None, "p"]:
            with self.assertRaises(ValueError):
                store.decide(db, proposal["key"], "approved", candidate=invalid)
        store.decide(db, proposal["key"], "approved", candidate="b")
        action = json.loads(db.execute("SELECT data FROM proposals").fetchone()[0])["action"]
        self.assertEqual((action["account_id"], action["type"]), ("b", "chow"))
        self.assertEqual(proposal["choices"]["a"]["type"], "patch")

    def test_resume_chow_after_failed_link(self):
        old = {
            "account_id": "old",
            "parent_id": "other",
            "lifetime_revenue": 100,
            "outstanding_ar": 25,
            "chow_current_account": "",
        }
        fields = {
            "name": "New",
            "billing_street": "12 Main St",
            "billing_city": "Town",
            "billing_state": "OH",
            "parent_id": "p",
        }
        action = {"type": "chow", "before": old.copy(), "account_id": "old", "fields": fields}
        accounts = [old]
        db = store.connect(":memory:")
        store.add_proposals(db, [{"key": "k", "kind": "ownership_change", "action": action}])
        store.decide(db, "k", "approved")
        with (
            patch.object(crm_client, "all_accounts", return_value=accounts),
            patch.object(
                crm_client, "request", side_effect=[{"account_id": "new"}, TimeoutError(), {}]
            ) as request,
        ):
            self.assertEqual(crm_client.apply_approved(db, False)[0]["result"], "blocked")
            accounts.append(dict(fields, account_id="new"))
            self.assertEqual(crm_client.apply_approved(db, False)[0]["result"], "applied")
            self.assertEqual(crm_client.apply_approved(db, False), [])
            self.assertEqual(
                [call.args[0] for call in request.call_args_list], ["POST", "PATCH", "PATCH"]
            )
            request.assert_called_with("PATCH", "/accounts/old", {"chow_current_account": "new"})
