from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field


@dataclass
class Facility:
    slug: str
    name: str
    city: str = ""
    state: str = ""
    zip: str = ""
    address: str = ""
    care_offerings: list = field(default_factory=list)
    administrator: str = ""
    phone: str = ""
    parent_company: str = ""
    source_url: str = ""
    crm_id: str = ""

    @property
    def content_hash(self) -> str:
        d = asdict(self)
        d.pop("source_url", None)
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]

    def to_dict(self):
        return {**asdict(self), "content_hash": self.content_hash}


def norm_text(s: str) -> str:
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


STOP = {"the", "of", "at", "and", "bellhaven", "senior", "living", "healthcare", "centre", "center"}


def name_tokens(name: str) -> set:
    return {t for t in norm_text(name).split() if t not in STOP}


def norm_phone(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    return d[1:] if len(d) == 11 and d.startswith("1") else d


def address_key(addr: str) -> str:
    tokens = norm_text(addr).split()
    aliases = {
        "street": "st",
        "avenue": "ave",
        "road": "rd",
        "lane": "ln",
        "drive": "dr",
        "boulevard": "blvd",
        "north": "n",
        "south": "s",
        "east": "e",
        "west": "w",
        "northeast": "ne",
        "northwest": "nw",
        "southeast": "se",
        "southwest": "sw",
    }
    return " ".join(aliases.get(t, t) for t in tokens) if tokens and tokens[0].isdigit() else ""
