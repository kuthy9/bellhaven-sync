"""Apply approved Bellhaven reconciliation proposals. Idempotent: every
write is preceded by a live-state check; re-running makes no changes.
Auth: BELLHAVEN_API_TOKEN env for normal use; in Muse, falls back to the
registered connector surrogate (token never stored in this repo)."""
import json, os, sys, urllib.request, urllib.parse

BASE = "https://analyst-assessment-production.up.railway.app/api/v1"
HOST = "analyst-assessment-production.up.railway.app"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): raise RuntimeError("redirect refused")

def request(method, path, body=None, params=None):
    url = BASE + path + (("?" + urllib.parse.urlencode(params)) if params else "")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    token = os.environ.get("BELLHAVEN_API_TOKEN")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    else:
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(req, "custom.clipboard-assessment", allowed_hosts=[HOST])
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as r:
        raw = r.read().decode()
        return json.loads(raw) if raw else {}

def all_accounts():
    items, page = [], 1
    while True:
        d = request("GET", "/accounts", params={"page": page, "page_size": 50})
        batch = d.get("items") or d.get("results") or d.get("data") or (d if isinstance(d, list) else [])
        items += batch
        if len(batch) < 50: return items
        page += 1

def all_contacts():
    items, page = [], 1
    while True:
        d = request("GET", "/contacts", params={"page": page, "page_size": 50})
        batch = d.get("items") or d.get("results") or d.get("data") or (d if isinstance(d, list) else [])
        items += batch
        if len(batch) < 50: return items
        page += 1

DRY = "--apply" not in sys.argv
log = []
def patch(acc, fields, why):
    diff = {k: v for k, v in fields.items() if str(acc.get(k) or "") != str(v or "")}
    if not diff:
        log.append(f"SKIP (already) {acc['name']}: {why}"); return acc
    log.append(f"{'WOULD PATCH' if DRY else 'PATCH'} {acc['name']} [{acc['account_id']}] {diff} -- {why}")
    if not DRY:
        request("PATCH", f"/accounts/{acc['account_id']}", diff)
        acc.update(diff)
    return acc

def create(fields, why, accounts):
    # idempotency: same name+city already under same parent
    for a in accounts:
        if a["name"] == fields["name"] and a.get("billing_city") == fields.get("billing_city") \
           and a.get("parent_id") == fields.get("parent_id"):
            log.append(f"SKIP (exists) {fields['name']} [{a['account_id']}]"); return a
    log.append(f"{'WOULD CREATE' if DRY else 'CREATE'} {fields} -- {why}")
    if DRY:
        fake = dict(fields, account_id="DRYRUN-" + fields["name"]); accounts.append(fake); return fake
    created = request("POST", "/accounts", fields)
    # API may wrap; normalize
    rec = created.get("account") or created.get("item") or created.get("data") or created
    if "name" not in rec:  # API returns only {account_id/id, ...}
        rec = dict(fields, account_id=rec.get("account_id") or rec.get("id"))
    accounts.append(rec); return rec

def ensure_contact(account_id, name, contacts):
    if not name or account_id.startswith("DRYRUN"): 
        if name: log.append(f"{'WOULD CREATE' if DRY else 'CREATE'} contact {name} -> {account_id}")
        return
    if any(c.get("account_id") == account_id and c.get("name") == name for c in contacts):
        log.append(f"SKIP contact exists {name}"); return
    log.append(f"{"WOULD CREATE" if DRY else "CREATE"} contact {name} (Administrator) -> {account_id}")
    if not DRY:
        r=request("POST", "/contacts", {"account_id": account_id, "name": name, "title": "Administrator", "is_active": True}); contacts.append(r.get("contact") or r)

def main():
    accounts = all_accounts(); contacts = all_contacts()
    by_id = {a["account_id"]: a for a in accounts}
    parent = next(a for a in accounts if a["name"].startswith("Bellhaven Senior Living"))
    P = parent["account_id"]
    def find(name=None, city=None, street_contains=None):
        for a in accounts:
            if name and a["name"] != name: continue
            if city and a.get("billing_city") != city: continue
            if street_contains and street_contains.lower() not in (a.get("billing_street") or "").lower(): continue
            return a
        raise KeyError((name, city, street_contains))

    # 1) Name / phone / address fixes on already-Bellhaven accounts (website = source of truth)
    fixes = [
        ("Bellhaven of Sycamore Ridge", {"name": "Bellhaven at Sycamore Ridge", "phone": "(260) 365-6510"}),
        ("Arbors at Bellhaven Dayton", {"name": "The Arbors at Bellhaven - Dayton", "phone": "(260) 254-7592"}),
        ("Bellhaven Health Care Center of Ashland", {"name": "Bellhaven Healthcare Centre of Ashland", "phone": "(517) 314-5115"}),
        ("Riverbend Manor Care Center", {"name": "Bellhaven of Chagrin Falls", "phone": "(231) 283-7448"}),
        ("Sunny Acres Retirement Home", {"name": "Bellhaven Willow Creek", "phone": "(419) 394-5494"}),
        ("Chesterton Senior Commons", {"name": "Bellhaven of Chesterton"}),
        ("Bellhaven of Ashtabula", {"billing_street": "3156 W Prospect Rd"}),
        ("Bellhaven of Goshen", {"phone": "(330) 405-6040"}),
        ("Bellhaven of Defiance", {"phone": "(330) 691-2711"}),
        ("Bellhaven of Marion", {"phone": "(517) 847-7948"}),
        ("Bellhaven of Port Clinton", {"phone": "(330) 733-6423"}),
        ("Bellhaven Shores of Erie", {"phone": "(614) 792-9343"}),
        ("Bellhaven Gardens of Monroe", {"phone": "(814) 412-2218"}),
        ("Bellhaven Rehab and Nursing of Grove City", {"name": "Bellhaven Rehabilitation & Nursing of Grove City"}),
        ("Bellhaven of Portsmouth", {"billing_zip": "45662"}),
    ]
    for name, fields in fixes:
        # after a rename, a re-run finds it by the new name
        try: acc = find(name=name)
        except KeyError: acc = find(name=fields.get("name"))
        patch(acc, fields, "website name/phone/address fix")

    # 2) Wrong parent, no AR -> reparent directly (CHOW SOP)
    patch(find("Bellhaven Crossings of Lima"),
          {"parent_id": P, "phone": "(231) 539-3617"}, "Lima: rev>0 but AR=0, reparent per SOP")
    patch(find("Cedar Trail of Zanesville") if any(a["name"]=="Cedar Trail of Zanesville" for a in accounts) else find("Bellhaven of Zanesville"),
          {"parent_id": P, "name": "Bellhaven of Zanesville", "phone": "(814) 599-2533"},
          "Zanesville: rev/AR 0, admin matches website, reparent+rename")
    patch(find("Bellhaven Meadows of Findlay"), {"parent_id": P},
          "Findlay: homepage 35th community, no parent -> Bellhaven")

    # Kettering: 3 same-address accounts, all rev/AR 0. Reparent the parentless
    # one + rename; mark the other two duplicates of it.
    ket = find("Kettering Nursing & Rehabilitation") if any(a["name"]=="Kettering Nursing & Rehabilitation" for a in accounts) else find("Bellhaven of Kettering")
    patch(ket, {"parent_id": P, "name": "Bellhaven of Kettering", "phone": "(231) 269-5449"},
          "Kettering survivor (was parentless, rev/AR 0)")
    for dup_name in ["Kettering Care Centre", "Kettering Senior Campus"]:
        d = find(dup_name)
        patch(d, {"duplicate_of_account": ket["account_id"], "status": "Inactive",
                  "note": "Duplicate of Bellhaven of Kettering (same address 3313 Wilmington Pike); website lists Bellhaven."},
              "Kettering duplicate cleanup")
    ensure_contact(ket["account_id"], "Priya Ashby", contacts)

    # 3) CHOW with revenue + AR>0: create new under Bellhaven, old untouched
    #    except chow_current_account pointer.
    for old_name, new_fields, admin in [
        ("Bellhaven of Tiffin",
         {"name": "Bellhaven of Tiffin", "parent_id": P, "billing_street": "45 St Lawrence Dr",
          "billing_city": "Tiffin", "billing_state": "OH", "billing_zip": "44883",
          "care_type": "Skilled Nursing", "status": "Active", "phone": "(260) 589-2589",
          "note": "CHOW: acquired by Bellhaven per website; prior Cedar Trail account retained for revenue/AR history."},
         "Walt Osei"),
        ("Bellhaven of Marietta",
         {"name": "Bellhaven of Marietta", "parent_id": P, "billing_street": "805 Colegate Dr",
          "billing_city": "Marietta", "billing_state": "OH", "billing_zip": "45750",
          "care_type": "Skilled Nursing", "status": "Active", "phone": "(614) 337-1967",
          "note": "CHOW: acquired by Bellhaven per website; prior Cedar Trail account retained for revenue/AR history."},
         "Rosa Dietz"),
    ]:
        old = find(old_name)  # first match may be the new one on re-run; prefer non-Bellhaven
        olds = [a for a in accounts if a["name"] == old_name and a.get("parent_id") != P]
        old = olds[0] if olds else old
        new = create(new_fields, f"CHOW {old_name}: rev={old.get('lifetime_revenue')} AR={old.get('outstanding_ar')}", accounts)
        if old.get("parent_id") != P:
            patch(old, {"chow_current_account": new["account_id"]},
                  "CHOW pointer to current Bellhaven account; financials untouched")
        ensure_contact(new["account_id"], admin, contacts)

    # 4) New facilities on website with no CRM account
    for fields, admin in [
        ({"name": "Bellhaven of Batavia", "billing_street": "2000 Hospital Dr", "billing_city": "Batavia",
          "billing_state": "OH", "billing_zip": "45103", "care_type": "Skilled Nursing", "phone": "(231) 698-3092"}, "Elaine Lindqvist"),
        ({"name": "Bellhaven of Carlisle", "billing_street": "640 Walnut Bottom Rd", "billing_city": "Carlisle",
          "billing_state": "PA", "billing_zip": "17015", "care_type": "Skilled Nursing", "phone": "(260) 386-7765"}, "Ken Ashby"),
        ({"name": "Amberly Manor", "billing_street": "4390 Darrow Rd", "billing_city": "Hudson",
          "billing_state": "OH", "billing_zip": "44236", "care_type": "Assisted Living", "phone": "(330) 228-4392"}, "Tom Trent"),
        ({"name": "Bellhaven at Union Square", "billing_street": "118 Union Square Dr", "billing_city": "New Albany",
          "billing_state": "OH", "billing_zip": "43054", "care_type": "Assisted Living", "phone": "(330) 519-9639"}, "Phil Holloway"),
    ]:
        fields.update(parent_id=P, status="Active",
                      note="On Bellhaven website; no prior CRM account. Created from website listing.")
        rec = create(fields, "new facility", accounts)
        ensure_contact(rec["account_id"], admin, contacts)

    # 5) Bellhaven CRM accounts no longer on website
    for name in ["Bellhaven Care Center of Alliance", "Bellhaven of Coldwater"]:
        patch(find(name), {"status": "Inactive",
              "note": "Not on Bellhaven website (34 communities checked); sold/closed candidate. Marked Inactive, not deleted."},
              "CRM-only Bellhaven")
    # Sandusky: sold to Millstone (same address). Rev+AR>0 -> keep old, point CHOW.
    sand = find("Bellhaven of Sandusky"); mill = find("Millstone Care of Sandusky")
    patch(sand, {"chow_current_account": mill["account_id"], "status": "Inactive",
                 "note": "Sold: Millstone Care of Sandusky now operates at 2715 Columbus Ave; not on Bellhaven website. Retained for revenue/AR history."},
          "Sandusky CHOW-out")
    # Owosso duplicate pair: keep phone-matching copy
    ow = [a for a in accounts if a["name"] == "Bellhaven of Owosso"]
    keep = next(a for a in ow if a.get("phone") == "(734) 503-1363")
    for a in ow:
        if a["account_id"] != keep["account_id"]:
            patch(a, {"duplicate_of_account": keep["account_id"], "status": "Inactive",
                      "note": "Duplicate of Bellhaven of Owosso (same address; kept copy matches website phone)."},
                  "Owosso duplicate")
    # Same-address other-parent duplicates where Bellhaven copy is website-correct
    for dup_name, keep_name in [
        ("Harborview Nursing & Rehab of Port Clinton", "Bellhaven of Port Clinton"),
        ("Harborview Shores of Erie", "Bellhaven Shores of Erie"),
        ("Cedar Trail of Monroe", "Bellhaven Gardens of Monroe"),
        ("Monroe Gardens Care Center", "Bellhaven Gardens of Monroe"),
    ]:
        patch(find(dup_name),
              {"duplicate_of_account": find(keep_name)["account_id"], "status": "Inactive",
               "note": f"Duplicate/same-address stale record; website lists {keep_name} at this address under Bellhaven."},
              "same-address duplicate cleanup")

    print("\n".join(log))
    writes = [l for l in log if l.startswith(("PATCH", "CREATE", "WOULD"))]
    print(f"\n{'DRY-RUN' if DRY else 'APPLIED'}: {len(writes)} writes, {len(log)-len(writes)} skips")

if __name__ == "__main__":
    main()
