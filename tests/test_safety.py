import unittest
from unittest.mock import patch
from clipboard_assessment import crm_client, store
from clipboard_assessment.models import address_key

class SafetyTests(unittest.TestCase):
    def test_chow_matrix(self):
        for revenue, ar, expected in [(0,0,False),(100,0,False),(0,100,False),(100,100,True)]:
            self.assertEqual(crm_client.requires_chow({"lifetime_revenue":revenue,"outstanding_ar":ar}),expected)

    def test_address(self):
        self.assertEqual(address_key("120 North Main Street"),address_key("120 N Main St"))
        self.assertNotEqual(address_key("120 North Main Street"),address_key("120 North Oak Street"))

    def test_approval_gate(self):
        db=store.connect(":memory:")
        proposals=[{"key":k,"kind":"fix_needed","action":{"type":"patch"}} for k in ("pending","rejected","approved")]
        store.add_proposals(db,proposals)
        store.decide(db,"rejected","rejected")
        store.decide(db,"approved","approved")
        with patch.object(crm_client,"execute") as execute:
            crm_client.apply_approved(db)
            execute.assert_not_called()
            crm_client.apply_approved(db,dry_run=False)
            execute.assert_called_once()
            crm_client.apply_approved(db,dry_run=False)
            execute.assert_called_once()
        self.assertEqual(store.add_proposals(db,proposals),0)

    def test_chow_preserves_old(self):
        old={"account_id":"old","parent_id":"previous","lifetime_revenue":100,"outstanding_ar":10}
        fields={"name":"New","parent_id":"correct","billing_street":"10 Main","billing_city":"Town","billing_state":"OH"}
        with patch.object(crm_client,"all_accounts",return_value=[old]), patch.object(crm_client,"request",side_effect=[{"account_id":"new"},{}]) as request:
            crm_client.execute({"type":"chow","account_id":"old","before":old,"fields":fields})
            self.assertEqual(request.call_args_list[1].args,("PATCH","/accounts/old",{"chow_current_account":"new"}))

    def test_direct_reparent_blocked(self):
        old={"account_id":"old","parent_id":"previous","lifetime_revenue":100,"outstanding_ar":10}
        with patch.object(crm_client,"all_accounts",return_value=[old]), patch.object(crm_client,"request") as request:
            with self.assertRaises(ValueError):
                crm_client.execute({"type":"patch","account_id":"old","before":old,"fields":{"parent_id":"correct"}})
            request.assert_not_called()
