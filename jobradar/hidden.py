"""Reads the hidden block of data that many pages have about their jobs.

Google Jobs asks for it (it is called JSON-LD), and it is the same on every site.
"""

from __future__ import annotations

import json
import re
from html import unescape

from .models import Job
from .text import clean, utc_day, with_mode

_DATA = re.compile(r"<script[^>]+type=[\"']?application/ld\+json[\"']?[^>]*>(.*?)</script>", re.I | re.S)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def hidden_jobs(page: str) -> list[Job]:
    """Every job in the hidden blocks of a page. They have no id yet, and `url` is "" when the block has none."""
    return [_job(item) for item in postings(page)]


def postings(page: str) -> list[dict]:
    """The same, with everything that the page says about each job."""
    found = []
    for block in _DATA.findall(page):
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for item in _walk(data):
            kind = item.get("@type")
            if "JobPosting" in (kind if isinstance(kind, list) else [kind]):
                found.append(item)
    return found


def page_title(page: str) -> str:
    title = _TITLE.search(page)
    return clean(unescape(title[1])) if title else ""


def _walk(data: object):
    """Every object in the block, also the ones inside lists and graphs."""
    if isinstance(data, list):
        for item in data:
            yield from _walk(item)
    elif isinstance(data, dict):
        yield data
        yield from _walk(data.get("@graph") or [])
        yield from _walk(data.get("itemListElement") or [])
        yield from _walk(data.get("item") or [])


def _job(item: dict) -> Job:
    places = item.get("jobLocation") or []
    places = [_place(place) for place in (places if isinstance(places, list) else [places])]
    place = "; ".join(dict.fromkeys(place for place in places if place))
    return Job(
        id="",
        title=clean(unescape(str(item.get("title") or item.get("name") or ""))),
        url=clean(item.get("url")),
        place=with_mode(place, "remote" if "TELECOMMUTE" in str(item.get("jobLocationType")).upper() else ""),
        posted=utc_day(item.get("datePosted")),
    )


def _place(place: object) -> str:
    address = place.get("address") if isinstance(place, dict) else place
    if not isinstance(address, dict):
        return clean(address)
    parts = [address.get(part) for part in ("addressLocality", "addressRegion", "addressCountry")]
    return ", ".join(clean(part.get("name") if isinstance(part, dict) else part) for part in parts if part)
