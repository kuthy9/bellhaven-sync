"""Score website facilities against CRM accounts."""

from __future__ import annotations

from difflib import SequenceMatcher

from .models import Facility, address_key, name_tokens, norm_phone, norm_text


def score(a: Facility, b: Facility) -> tuple[float, dict]:
    why = {}
    if a.slug and a.slug == b.slug:
        why["slug"] = 1.0
    ta, tb = name_tokens(a.name), name_tokens(b.name)
    jac = len(ta & tb) / len(ta | tb) if ta | tb else 0
    seq = SequenceMatcher(None, norm_text(a.name), norm_text(b.name)).ratio()
    why["name"] = round(max(jac, seq), 3)
    same_city = norm_text(a.city) == norm_text(b.city) and bool(a.city)
    same_state = a.state.upper() == b.state.upper() and bool(a.state)
    why["city_state"] = 1.0 if same_city and same_state else 0.0
    why["address"] = (
        1.0 if address_key(a.address) and address_key(a.address) == address_key(b.address) else 0.0
    )
    why["phone"] = (
        1.0 if norm_phone(a.phone) and norm_phone(a.phone) == norm_phone(b.phone) else 0.0
    )
    if why.get("slug") or (why["address"] and why["city_state"]):
        return 1.0, why
    s = 0.45 * why["name"] + 0.20 * why["city_state"] + 0.20 * why["address"] + 0.15 * why["phone"]
    # same city+phone with a renamed facility still deserves review
    if why["city_state"] and why["phone"]:
        s = max(s, 0.75)
    return round(s, 3), why
