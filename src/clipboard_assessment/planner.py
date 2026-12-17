"""Build explicit reviewable actions from current website and CRM records."""
import hashlib
import json
from .models import Facility, address_key, norm_text, norm_phone
from .matching import score
from .crm_client import requires_chow

def plan(facilities, accounts):
    parents = [a for a in accounts if a["name"] == "Bellhaven Senior Living"]
    if len(parents) != 1:
        raise ValueError("Expected exactly one Bellhaven parent")
    parent = parents[0]["account_id"]
    candidates = [a for a in accounts if a["account_id"] != parent
                  and not a.get("duplicate_of_account") and not a.get("chow_current_account")
                  and a.get("status") != "Inactive"]
    def facility(a):
        return Facility(slug="", name=a["name"], address=a.get("billing_street") or "",
            city=a.get("billing_city") or "", state=a.get("billing_state") or "",
            zip=a.get("billing_zip") or "", phone=a.get("phone") or "",
            crm_id=a["account_id"])
    proposals, used, protected = [], set(), set()
    def emit(kind, s, a, action, evidence):
        p = {"kind":kind, "score":evidence.get("score",0), "evidence":evidence,
             "scraped":s.to_dict() if s else None, "crm":facility(a).to_dict() if a else None,
             "action":action}
        p["key"] = hashlib.sha256(json.dumps(p,sort_keys=True).encode()).hexdigest()
        proposals.append(p)
    def change(a, fields, kind="patch"):
        before = {k:a.get(k) for k in set(fields)|{"parent_id","lifetime_revenue","outstanding_ar","chow_current_account"}}
        return {"type":kind,"account_id":a["account_id"],"before":before,"fields":fields}
    for s in facilities:
        ranked = sorted([(score(s,facility(a))[0],a) for a in candidates],key=lambda x:-x[0])
        plausible = [(v,a) for v,a in ranked if v>=0.70]
        protected.update(a["account_id"] for _,a in plausible)
        exact = [a for _,a in plausible if address_key(s.address) and address_key(s.address)==address_key(a.get("billing_street") or "")
                 and norm_text(s.city)==norm_text(a.get("billing_city") or "") and s.state==a.get("billing_state")]
        fields = {"name":s.name,"billing_street":s.address,"billing_city":s.city,
                  "billing_state":s.state,"billing_zip":s.zip,"phone":s.phone,"care_type":", ".join(s.care_offerings),"parent_id":parent,"status":"Active"}
        if not plausible:
            if any(address_key(s.address) == address_key(x.get("billing_street") or "") and norm_text(s.city)==norm_text(x.get("billing_city") or "") for x in accounts if x.get("status")=="Inactive"):
                emit("ambiguous",s,None,None,{"reason":"Inactive account at same address; investigate before creating"})
                continue
            emit("new_facility",s,None,{"type":"create","fields":fields},{"score":0,"reason":"No plausible active account"})
            continue
        best, a = plausible[0]
        if len(exact)>1:
            preferred = [x for x in exact if x.get("parent_id")==parent and norm_phone(s.phone) and norm_phone(x.get("phone"))==norm_phone(s.phone)]
            if len(preferred)==1:
                a=preferred[0]
            else:
                emit("ambiguous",s,a,None,{"score":best,"candidates":exact})
                continue
        elif len(exact)==1:
            a=exact[0]
        elif best<0.92 or (len(plausible)>1 and best-plausible[1][0]<0.05):
            emit("ambiguous",s,a,None,{"score":best,"candidates":[x for _,x in plausible]})
            continue
        if a["account_id"] in used:
            emit("ambiguous",s,a,None,{"score":best,"reason":"Account already matched"})
            continue
        used.add(a["account_id"])
        diff={k:v for k,v in fields.items() if v and a.get(k)!=v}
        if diff:
            chow=a.get("parent_id")!=parent and requires_chow(a)
            emit("ownership_change" if "parent_id" in diff else "fix_needed",s,a,
                 change(a,fields if chow else diff,"chow" if chow else "patch"),
                 {"score":best,"website":s.source_url,"crm":a})
        for duplicate in exact:
            if duplicate["account_id"]==a["account_id"]:
                continue
            if float(duplicate["lifetime_revenue"]) or float(duplicate["outstanding_ar"]):
                emit("ambiguous",s,duplicate,None,{"reason":"Same address with billing history; investigate ownership"})
            else:
                emit("duplicate",s,duplicate,change(duplicate,{"status":"Inactive","duplicate_of_account":a["account_id"],
                    "note":"Duplicate candidate at the same address; surviving account matches website."}),{"score":1,"survivor":a})
    for a in candidates:
        if a.get("parent_id")==parent and a["account_id"] not in protected and a["account_id"] not in used and a.get("status")!="Needs Review":
            emit("crm_only",None,a,change(a,{"status":"Needs Review","note":"Not found in current website directory; verify ownership or closure."}),
                 {"reason":"Absent from current directory; closure not established"})
    return proposals
