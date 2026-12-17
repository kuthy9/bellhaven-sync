"""Match scraped facilities to CRM records; propose ownership changes.
Never auto-delete: CRM-only => sold/closed *candidate* for human review.
Renames after acquisition are the hard case, so address/phone/city carry
weight independent of name."""
from __future__ import annotations
from difflib import SequenceMatcher
from .models import Facility, name_tokens, norm_phone, norm_text, address_key

AUTO, REVIEW = 0.92, 0.70

def score(a: Facility, b: Facility) -> tuple[float, dict]:
    why = {}
    if a.slug and a.slug == b.slug: why["slug"] = 1.0
    ta, tb = name_tokens(a.name), name_tokens(b.name)
    jac = len(ta & tb) / len(ta | tb) if ta | tb else 0
    seq = SequenceMatcher(None, norm_text(a.name), norm_text(b.name)).ratio()
    why["name"] = round(max(jac, seq), 3)
    why["city_state"] = 1.0 if (a.city, a.state) == (b.city, b.state) and a.city else 0.0
    why["address"] = 1.0 if address_key(a.address) and address_key(a.address) == address_key(b.address) else 0.0
    why["phone"] = 1.0 if norm_phone(a.phone) and norm_phone(a.phone) == norm_phone(b.phone) else 0.0
    if why.get("slug") or (why["address"] and why["city_state"]):
        return 1.0, why
    s = .45*why["name"] + .20*why["city_state"] + .20*why["address"] + .15*why["phone"]
    # same city+phone with a renamed facility still deserves review
    if why["city_state"] and why["phone"]: s = max(s, 0.75)
    return round(s, 3), why

def match(scraped: list[Facility], crm: list[Facility]) -> list[dict]:
    proposals, used = [], set()
    for s in scraped:
        ranked = sorted(((score(s, c)[0], score(s, c)[1], c) for c in crm),
                        key=lambda x: -x[0])
        best, why, cand = ranked[0] if ranked else (0, {}, None)
        margin = best - (ranked[1][0] if len(ranked) > 1 else 0)
        if cand and best >= AUTO and margin >= 0.05:
            kind = "match"
            if cand.parent_company != s.parent_company:
                kind = "ownership_change"   # bought by this parent
            used.add(cand.crm_id or cand.slug)
        elif cand and best >= REVIEW:
            kind = "needs_review"
        else:
            kind, cand = "new_facility", None  # acquisition / not yet in CRM
        proposals.append({
            "kind": kind, "score": best, "margin": round(margin,3), "evidence": why,
            "scraped": s.to_dict(),
            "crm": cand.to_dict() if cand else None,
            # deterministic idempotency key: same inputs => same proposal
            "key": f"{s.slug}:{cand.crm_id if cand else '-'}:{s.content_hash}:{kind}",
        })
    for c in crm:
        if (c.crm_id or c.slug) not in used:
            # Only flag if no scraped facility plausibly is it (avoid
            # double-flagging the review queue's candidates).
            if not any(p["crm"] and p["crm"]["slug"] == c.slug and p["kind"]=="needs_review"
                       for p in proposals):
                proposals.append({"kind":"crm_only_sold_or_closed_candidate",
                    "score":0,"margin":0,"evidence":{},"scraped":None,
                    "crm":c.to_dict(),"key":f"-:{c.crm_id or c.slug}:{c.content_hash}:crm_only"})
    return proposals
