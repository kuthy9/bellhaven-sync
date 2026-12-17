"""Scrape Bellhaven-style directory + detail pages. Stdlib only.
Observed: /communities lists name/city/state/care with detail links
/communities/<slug>; detail pages carry Address, Care Offerings,
Administrator, Phone (sometimes compressed into one line)."""
from __future__ import annotations
import re, time, urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from .models import Facility

UA = {"User-Agent": "clipboard-assessment/0.1 (candidate take-home)"}

def fetch(url: str, timeout=20) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

class _Text(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.links=[]; self._a=None
    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._a = dict(attrs).get("href","")
        if tag in ("p","div","li","h1","h2","h3","dt","dd","br","tr"):
            self.parts.append("\n")
    def handle_endtag(self, tag):
        if tag == "a" and self._a is not None:
            self.links.append(self._a); self._a=None
    def handle_data(self, data):
        if data.strip(): self.parts.append(data.strip())

def page_text(html: str):
    p=_Text(); p.feed(html)
    lines=[l.strip() for l in "\n".join(p.parts).splitlines() if l.strip()]
    return lines, p.links

DETAIL_RE = re.compile(r"/communities/([a-z0-9-]+)/?$")

def directory_slugs(html: str, base: str):
    _, links = page_text(html)
    slugs, nxt = [], None
    for href in links:
        u = urljoin(base, href); path = urlparse(u).path
        m = DETAIL_RE.search(path)
        if m and m.group(1) not in slugs: slugs.append(m.group(1))
        if re.search(r"(page=\d+|/page/\d+)", u) and u != base: nxt = u
    return slugs, nxt

def parse_detail(html: str, slug: str, url: str, parent="Bellhaven Senior Living") -> Facility:
    lines, _ = page_text(html)
    text = "\n".join(lines)
    name = lines[0].split("—")[0].strip() if lines else slug.replace("-"," ").title()
    def field(label, labels=("Address","Care Offerings","Administrator","Phone")):
        # labelled block, or compressed "Address, X, Care Offerings, Y, ..."
        m = re.search(rf"{label}[,:]?\s*\n?\s*(.+?)(?=\n(?:{'|'.join(labels)})\b|,\s*(?:{'|'.join(labels)})\b|\Z)",
                      text, re.S)
        return re.sub(r"\s+", " ", m.group(1)).strip(" ,") if m else ""
    addr_raw = field("Address")
    city=state=zipc=""; street=addr_raw
    m = (re.search(r"(.+?),\s*([A-Za-z .]+),\s*([A-Z]{2})\s*(\d{5})", addr_raw)
         or re.search(r"(.+?\b(?:St|Street|Ave|Avenue|Blvd|Road|Rd|Lane|Ln|Drive|Dr|Court|Ct|Way|Pkwy)\.?)\s+"
                      r"([A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+)?),\s*([A-Z]{2})\s*(\d{5})", addr_raw))
    if m: street, city, state, zipc = m.group(1), m.group(2), m.group(3), m.group(4)
    else:
        m = re.search(r"([A-Za-z .]+),\s*([A-Z]{2})\s*(\d{5})", addr_raw)
        if m: city, state, zipc = m.group(1).strip(), m.group(2), m.group(3)
        street = addr_raw.split(city)[0].strip(" ,") if city else addr_raw
    care = field("Care Offerings")
    offerings=[c for c in ("Assisted Living","Memory Support",
               "Short-Term Rehabilitation & Nursing","Short-Term Rehabilitation","Nursing")
               if c.lower() in care.lower()]
    phone_m = re.search(r"\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}", field("Phone") or text)
    return Facility(slug=slug, name=name, city=city, state=state, zip=zipc,
                    address=street, care_offerings=offerings,
                    administrator=field("Administrator"),
                    phone=phone_m.group(0) if phone_m else "",
                    parent_company=parent, source_url=url)

def scrape(base: str, delay=0.5, fetch_fn=fetch, max_pages=20):
    """Idempotent by construction: returns {slug: Facility}; caller upserts
    by slug+content_hash, so re-runs with unchanged site produce no diff."""
    root = base.rstrip("/") + "/"
    origin = urlparse(root).netloc
    pending = [urljoin(root, "communities"), root]
    seen_pages, slugs = set(), set()
    while pending:
        url = pending.pop(0)
        if url in seen_pages:
            continue
        if len(seen_pages) >= max_pages:
            raise ValueError("Directory pagination limit exceeded")
        seen_pages.add(url)
        _, links = page_text(fetch_fn(url))
        for href in links:
            target = urljoin(url, href)
            parsed = urlparse(target)
            if parsed.netloc != origin:
                continue
            m = DETAIL_RE.search(parsed.path)
            if m:
                slugs.add(m.group(1))
            elif parsed.path.startswith("/communities") and re.search(r"page=\d+|/page/\d+", target):
                if target not in seen_pages:
                    pending.append(target)
        time.sleep(delay)
    out = {}
    for slug in sorted(slugs):
        url = urljoin(root, "communities/" + slug)
        out[slug] = parse_detail(fetch_fn(url), slug, url)
        time.sleep(delay)
    return out
