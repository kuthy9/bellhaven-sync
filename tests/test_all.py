import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from clipboard_assessment import scraper, matching, store
from clipboard_assessment.models import Facility

DIRECTORY = """<h1>Our Communities</h1>
<a href="/communities/bellhaven-of-maplewood">Bellhaven of Maplewood</a> Maplewood, OH Assisted Living
<a href="/communities/bellhaven-meadows-of-findlay">Bellhaven Meadows of Findlay</a> Findlay, OH
<a href="/communities?page=2">Next</a>"""
DETAIL_BLOCK = """<h1>Bellhaven Meadows of Findlay — Bellhaven Senior Living</h1>
<h2>Address</h2><p>1800 N Blanchard St</p><p>Findlay, OH 45840</p>
<h2>Care Offerings</h2><p>Assisted Living Memory Support</p>
<h2>Administrator</h2><p>Sam Pruitt</p><h2>Phone</h2><p>(231) 533-2969</p>"""
DETAIL_COMPRESSED = """<h1>Bellhaven of Maplewood — Bellhaven Senior Living</h1>
<p>Address, 210 Orchard Lane, Maplewood, OH 44280, Care Offerings, Assisted Living,
Administrator, Nadia Duval, Phone, (614) 250-9447</p>"""

class Scrape(unittest.TestCase):
    def test_directory_and_pagination(self):
        slugs, nxt = scraper.directory_slugs(DIRECTORY, "https://x/communities")
        self.assertEqual(slugs, ["bellhaven-of-maplewood","bellhaven-meadows-of-findlay"])
        self.assertIn("page=2", nxt)
    def test_detail_block(self):
        f = scraper.parse_detail(DETAIL_BLOCK, "bellhaven-meadows-of-findlay", "u")
        self.assertEqual((f.city,f.state,f.zip),("Findlay","OH","45840"))
        self.assertEqual(f.administrator,"Sam Pruitt"); self.assertIn("Memory Support",f.care_offerings)
    def test_detail_compressed(self):
        f = scraper.parse_detail(DETAIL_COMPRESSED, "bellhaven-of-maplewood", "u")
        self.assertEqual((f.city,f.state,f.phone),("Maplewood","OH","(614) 250-9447"))
        self.assertEqual(f.address,"210 Orchard Lane")

class Match(unittest.TestCase):
    def setUp(self):
        self.scraped=[Facility(slug="bellhaven-of-maplewood",name="Bellhaven of Maplewood",
            city="Maplewood",state="OH",address="210 Orchard Lane",phone="(614) 250-9447",
            parent_company="Bellhaven Senior Living"),
          Facility(slug="bellhaven-meadows-of-findlay",name="Bellhaven Meadows of Findlay",
            city="Findlay",state="OH",address="1800 N Blanchard St",phone="(231) 533-2969",
            parent_company="Bellhaven Senior Living")]
        self.crm=[Facility(slug="maplewood-care",name="Maplewood Care Center",crm_id="1",
            city="Maplewood",state="OH",address="210 Orchard Ln",phone="614-250-9447",
            parent_company="OldOwner Inc"),
          Facility(slug="gone",name="Gone Facility",crm_id="2",city="Akron",state="OH",
            parent_company="Bellhaven Senior Living")]
    def test_renamed_acquisition_and_new_and_sold(self):
        kinds={p["kind"] for p in matching.match(self.scraped,self.crm)}
        self.assertIn("ownership_change",kinds)   # renamed, same address+city
        self.assertIn("new_facility",kinds)       # Findlay not in CRM
        self.assertIn("crm_only_sold_or_closed_candidate",kinds)
    def test_idempotent_store(self):
        with tempfile.TemporaryDirectory() as d:
            db=store.connect(os.path.join(d,"s.db"))
            self.assertEqual(store.upsert_facilities(db,self.scraped)["new"],2)
            self.assertEqual(store.upsert_facilities(db,self.scraped)["unchanged"],2)
            props=matching.match(self.scraped,self.crm)
            n=store.add_proposals(db,props)
            self.assertGreater(n,0); self.assertEqual(store.add_proposals(db,props),0)

if __name__=="__main__": unittest.main()
