"""Scrape the Bellhaven community directory and detail pages."""

from __future__ import annotations

import re
import time
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from .models import Facility

UA = {"User-Agent": "bellhaven-sync/0.1"}


def fetch(url: str, timeout=20) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.links = []
        self._a = None
        self._ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self._ignored_depth += 1
            return
        if self._ignored_depth:
            return
        if tag == "a":
            self._a = dict(attrs).get("href", "")
        if tag in ("p", "div", "li", "h1", "h2", "h3", "dt", "dd", "br", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self._ignored_depth = max(0, self._ignored_depth - 1)
            return
        if self._ignored_depth:
            return
        if tag == "a" and self._a is not None:
            self.links.append(self._a)
            self._a = None

    def handle_data(self, data):
        if self._ignored_depth:
            return
        if data.strip():
            self.parts.append(data.strip())


def page_text(html: str):
    p = _Text()
    p.feed(html)
    lines = [l.strip() for l in "\n".join(p.parts).splitlines() if l.strip()]
    return lines, p.links


DETAIL_RE = re.compile(r"/communities/([a-z0-9-]+)/?$")


def parse_detail(html: str, slug: str, url: str, parent="Bellhaven Senior Living") -> Facility:
    lines, _ = page_text(html)
    text = "\n".join(lines)
    title = next((line for line in lines if "— Bellhaven Senior Living" in line), "")
    name = title.split("—")[0].strip() if title else slug.replace("-", " ").title()
    labels = ("Address", "Care Offerings", "Administrator", "Phone")

    def field_parts(label):
        """Return the lines between a label and the next detail label."""
        for index, line in enumerate(lines):
            if line.strip(" :,\t") != label:
                continue
            values = []
            for value in lines[index + 1 :]:
                if value.strip(" :,\t") in labels:
                    break
                values.append(value)
            if values:
                return values

        # Some pages use one comma-separated line.
        m = re.search(
            rf"{label}[,:]?\s*\n?\s*(.+?)(?=\n(?:{'|'.join(labels)})\b|,\s*(?:{'|'.join(labels)})\b|\Z)",
            text,
            re.DOTALL,
        )
        value = re.sub(r"\s+", " ", m.group(1)).strip(" ,") if m else ""
        return [value] if value else []

    address_parts = field_parts("Address")
    street = city = state = zipc = ""
    if len(address_parts) >= 2:
        street = " ".join(address_parts[:-1]).strip(" ,")
        locality = address_parts[-1]
        match = re.fullmatch(r"(.+?),\s*([A-Z]{2})\s+(\d{5}(?:-\d{4})?)", locality)
        if match:
            city, state, zipc = match.groups()
    else:
        address = address_parts[0] if address_parts else ""
        match = re.fullmatch(
            r"(.+?),\s*([^,]+),\s*([A-Z]{2})\s+(\d{5}(?:-\d{4})?)",
            address,
        )
        if match:
            street, city, state, zipc = match.groups()
        else:
            street = address

    care = " ".join(field_parts("Care Offerings"))
    offerings = [
        offering
        for offering in (
            "Assisted Living",
            "Memory Support",
            "Short-Term Rehabilitation & Nursing",
        )
        if offering.lower() in care.lower()
    ]
    phone_text = " ".join(field_parts("Phone")) or text
    phone_m = re.search(r"\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}", phone_text)
    return Facility(
        slug=slug,
        name=name,
        city=city,
        state=state,
        zip=zipc,
        address=street,
        care_offerings=offerings,
        administrator=" ".join(field_parts("Administrator")),
        phone=phone_m.group(0) if phone_m else "",
        parent_company=parent,
        source_url=url,
    )


def scrape(base: str, delay=0.5, fetch_fn=fetch, max_pages=20):
    """Return the current community pages keyed by URL slug."""
    root = base.rstrip("/") + "/"
    origin = urlparse(root).netloc
    pending = [urljoin(root, "communities"), root]
    seen_pages, slugs = set(), set()
    directory = set()
    expected = listed = None
    while pending:
        url = pending.pop(0)
        if url in seen_pages:
            continue
        if len(seen_pages) >= max_pages:
            raise ValueError("Directory pagination limit exceeded")
        seen_pages.add(url)
        lines, links = page_text(fetch_fn(url))
        content = " ".join(lines)
        if url == root:
            total = re.search(r"(\d+) communit(?:y|ies)\b", content, re.IGNORECASE)
            expected = int(total[1]) if total else None
        else:
            count = re.search(r"(\d+) communit(?:y|ies) listed", content, re.IGNORECASE)
            if count:
                if listed is not None and listed != int(count[1]):
                    raise ValueError("Directory changed during scrape")
                listed = int(count[1])
        for href in links:
            target = urljoin(url, href)
            parsed = urlparse(target)
            if parsed.netloc != origin:
                continue
            m = DETAIL_RE.search(parsed.path)
            if m:
                slugs.add(m.group(1))
                if url != root:
                    directory.add(m.group(1))
            elif (
                parsed.path.startswith("/communities")
                and re.search(r"page=\d+|/page/\d+", target)
                and target not in seen_pages
            ):
                pending.append(target)
        time.sleep(delay)
    # The homepage sometimes features a location before it reaches the directory.
    if not directory or len(directory) != listed or len(slugs) != expected:
        raise ValueError(
            f"Check website counts: directory {len(directory)}/{listed}, overall {len(slugs)}/{expected}"
        )
    out = {}
    for slug in sorted(slugs):
        url = urljoin(root, "communities/" + slug)
        out[slug] = parse_detail(fetch_fn(url), slug, url)
        time.sleep(delay)
    return out
