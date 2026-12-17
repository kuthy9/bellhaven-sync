import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from clipboard_assessment import scraper, store
from clipboard_assessment.models import Facility
from clipboard_assessment.planner import plan

DETAIL_BLOCK = """<h1>Bellhaven Meadows of Findlay — Bellhaven Senior Living</h1>
<h2>Address</h2><p>1800 N Blanchard St</p><p>Findlay, OH 45840</p>
<h2>Care Offerings</h2><p>Assisted Living Memory Support</p>
<h2>Administrator</h2><p>Sam Pruitt</p><h2>Phone</h2><p>(231) 533-2969</p>"""
DETAIL_COMPRESSED = """<h1>Bellhaven of Maplewood — Bellhaven Senior Living</h1>
<p>Address, 210 Orchard Lane, Maplewood, OH 44280, Care Offerings, Assisted Living,
Administrator, Nadia Duval, Phone, (614) 250-9447</p>"""
DETAIL_MULTIWORD_STREET = """<title>Bellhaven of Kettering — Bellhaven Senior Living</title>
<dl><dt>Address</dt><dd>3313 Wilmington Pike<br>Kettering, OH 45429</dd>
<dt>Care Offerings</dt><dd>Short-Term Rehabilitation &amp; Nursing</dd>
<dt>Administrator</dt><dd>Priya Ashby</dd><dt>Phone</dt><dd>(231) 269-5449</dd></dl>"""


class Scrape(unittest.TestCase):
    def test_dynamic_count(self):
        root = "https://x/"
        pages = {
            root: "2 communities <a href='/communities/one'>One</a>",
            root + "communities": "1 community listed <a href='/communities/two'>Two</a>",
            root + "communities/one": DETAIL_BLOCK,
            root + "communities/two": DETAIL_COMPRESSED,
        }

        def run():
            return scraper.scrape(root, delay=0, fetch_fn=pages.__getitem__)

        self.assertEqual(len(run()), 2)
        pages[root] = "2 communities"
        with self.assertRaises(ValueError):
            run()
        pages[root] = "1 community"
        self.assertEqual(len(run()), 1)
        pages[root + "communities"] = "2 communities listed <a href='/communities/two'>Two</a>"
        with self.assertRaises(ValueError):
            run()

    def test_directory_and_pagination(self):
        root = "https://x/"
        pages = {
            root: "2 communities",
            root + "communities": """2 communities listed
                <a href="/communities/a">A</a><a href="?page=2">Next</a>""",
            root + "communities?page=2": '<a href="/communities/b">B</a>',
            root + "communities/a": DETAIL_BLOCK,
            root + "communities/b": DETAIL_COMPRESSED,
        }
        self.assertEqual(set(scraper.scrape(root, delay=0, fetch_fn=pages.__getitem__)), {"a", "b"})

    def test_detail_block(self):
        f = scraper.parse_detail(DETAIL_BLOCK, "bellhaven-meadows-of-findlay", "u")
        self.assertEqual((f.city, f.state, f.zip), ("Findlay", "OH", "45840"))
        self.assertEqual(f.administrator, "Sam Pruitt")
        self.assertIn("Memory Support", f.care_offerings)

    def test_detail_compressed(self):
        f = scraper.parse_detail(DETAIL_COMPRESSED, "bellhaven-of-maplewood", "u")
        self.assertEqual((f.city, f.state, f.phone), ("Maplewood", "OH", "(614) 250-9447"))
        self.assertEqual(f.address, "210 Orchard Lane")

    def test_detail_keeps_multiword_street_together(self):
        f = scraper.parse_detail(DETAIL_MULTIWORD_STREET, "bellhaven-of-kettering", "u")
        self.assertEqual(f.address, "3313 Wilmington Pike")
        self.assertEqual((f.city, f.state, f.zip), ("Kettering", "OH", "45429"))
        self.assertEqual(f.care_offerings, ["Short-Term Rehabilitation & Nursing"])


class Match(unittest.TestCase):
    def setUp(self):
        self.scraped = [
            Facility(
                slug="bellhaven-of-maplewood",
                name="Bellhaven of Maplewood",
                city="Maplewood",
                state="OH",
                address="210 Orchard Lane",
                phone="(614) 250-9447",
                parent_company="Bellhaven Senior Living",
            ),
            Facility(
                slug="bellhaven-meadows-of-findlay",
                name="Bellhaven Meadows of Findlay",
                city="Findlay",
                state="OH",
                address="1800 N Blanchard St",
                phone="(231) 533-2969",
                parent_company="Bellhaven Senior Living",
            ),
        ]
        self.crm = [
            {"account_id": "parent", "name": "Bellhaven Senior Living"},
            {
                "account_id": "1",
                "name": "Maplewood Care Center",
                "billing_city": "Maplewood",
                "billing_state": "OH",
                "billing_street": "210 Orchard Ln",
                "parent_id": "old",
                "lifetime_revenue": 0,
                "outstanding_ar": 0,
            },
            {
                "account_id": "2",
                "name": "Gone Facility",
                "billing_city": "Akron",
                "billing_state": "OH",
                "parent_id": "parent",
            },
        ]

    def test_renamed_acquisition_and_new_and_sold(self):
        kinds = {p["kind"] for p in plan(self.scraped, self.crm)}
        self.assertIn("ownership_change", kinds)  # renamed, same address+city
        self.assertIn("new_facility", kinds)  # Findlay not in CRM
        self.assertIn("crm_only", kinds)

    def test_idempotent_store(self):
        with tempfile.TemporaryDirectory() as d:
            db = store.connect(os.path.join(d, "s.db"))
            self.assertEqual(store.upsert_facilities(db, self.scraped)["new"], 2)
            self.assertEqual(store.upsert_facilities(db, self.scraped)["unchanged"], 2)
            props = plan(self.scraped, self.crm)
            n = store.add_proposals(db, props)
            self.assertGreater(n, 0)
            self.assertEqual(store.add_proposals(db, props), 0)


if __name__ == "__main__":
    unittest.main()
