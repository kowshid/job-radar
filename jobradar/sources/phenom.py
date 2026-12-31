"""Phenom: newest jobs first, 100 at a time. It runs on the company's own address."""

from __future__ import annotations

import json
import re
from collections import Counter
from urllib.parse import parse_qsl, urljoin, urlsplit

from ..models import Job, Newest, SourceError
from ..pages import company as name_on
from ..text import clean, utc_day
from ..web import Web, all_of

NAME = "Phenom"
MOST = 100
SHOWN = 9_900  # a search never shows more

_SETTING = r"\"{}\"\s*:\s*\"([^\"]+)\""
_DATA = re.compile(r"phApp\.ddo\s*=\s*")
_DETAILS = re.compile(r"^(?:https?://[^/]+)?/(?:[a-z]{2,6}/[a-z]{2}/)?job/", re.I)


def find_in_page(address: str, page: str) -> str | None:
    """A board is the address of a list: the search page, or the page of one category."""
    if "phApp" not in page:
        return None
    parts = urlsplit(address)
    words = [value for name, value in parse_qsl(parts.query) if name == "keywords"]
    return parts.netloc + parts.path + (f"?keywords={words[0]}" if words else "")


async def read(board: str, web: Web) -> list[Job]:
    async with web.session() as own:
        here, page = await own.get_page(f"https://{board}")
        site = f"https://{urlsplit(here).netloc}"
        shown, on_page = _first_list(page)
        body = {
            "lang": _setting(page, "locale") or "en_us",
            "deviceType": "desktop",
            "country": _setting(page, "country") or "us",
            "pageName": "search-results",
            "ddoKey": "refineSearch",
            "sortBy": "Most recent",
            "subsearch": "",
            "jobs": True,
            "counts": True,
            "all_fields": ["category", "country", "state", "city", "type"],
            "size": MOST,
            "clearAll": False,
            "jdsource": "facets",
            "isSliderEnable": False,
            "pageId": "page20",
            "siteType": "external",
            "keywords": dict(parse_qsl(urlsplit(here).query)).get("keywords", ""),
            "global": True,
            "selected_fields": _ticked(here, shown),
            "locationData": {},
        }
        key = own.cookie("csrf") or _setting(page, "csrfToken")
        headers = {"Origin": site, "Referer": here, **({"x-csrf-token": key} if key else {})}

        async def part(start: int) -> tuple[list[dict], int]:
            data = await own.post_json(f"{site}/widgets", {**body, "from": start}, headers)
            found = data.get("refineSearch") if isinstance(data, dict) else None
            if not isinstance(found, dict):
                raise SourceError("the site sent something other than its list of jobs")
            return (found.get("data") or {}).get("jobs") or [], int(found.get("totalHits") or 0)

        items, total = await part(0)
        if on_page and abs(total - on_page) > max(3, on_page * 0.05):
            raise SourceError(f"the page shows {on_page} jobs, but its search has {total}")
        if web.only_us and total > MOST:
            named = [clean(item.get("country")) for item in items]
            for country in dict.fromkeys(["United States of America", "United States", *named]):
                if "United States" not in country:
                    continue
                everywhere, body["selected_fields"] = (
                    body["selected_fields"],
                    _ticked(here, shown) | {"country": [country]},
                )
                found, number = await part(0)
                if number and all(clean(item.get("country")) == country for item in found):
                    items, total = found, number
                    break
                body["selected_fields"] = everywhere  # the site calls it something else
        days = [utc_day(item.get("postedDate")) for item in items]
        newest_first = all(days) and days == sorted(days, reverse=True)
        if total > len(items) and not newest_first:
            rest = await all_of(part(start) for start in range(MOST, min(total, SHOWN), MOST))
            items += [item for found, _ in rest for item in found]

    base = _setting(page, "baseUrl") or site + "/"
    jobs = [_job(item, base) for item in items if item.get("title")]
    return Newest(jobs, total) if total > len(items) else jobs


def _setting(page: str, name: str) -> str:
    found = re.search(_SETTING.format(name), page)
    return found[1].replace("\\/", "/") if found else ""


def _first_list(page: str) -> tuple[list[dict], int]:
    """The jobs that the page itself carries, and how many it says there are."""
    start = _DATA.search(page)
    try:
        data, _ = json.JSONDecoder().raw_decode(page, start.end()) if start else ({}, 0)
    except ValueError:
        return [], 0
    for name, part in data.items():
        if "refinesearch" in name.lower() and isinstance(part, dict):
            return (part.get("data") or {}).get("jobs") or [], int(part.get("totalHits") or 0)
    return [], 0


def _ticked(address: str, shown: list[dict]) -> dict[str, list[str]]:
    """The page of a category is a search with that category ticked. All its jobs share it."""
    if "/search-results" in address or not shown:
        return {}
    category, number = Counter(clean(job.get("category")) for job in shown).most_common(1)[0]
    return {"category": [category]} if category and number == len(shown) else {}


def _job(item: dict, base: str) -> Job:
    number = clean(item.get("jobId") or item.get("reqId") or item.get("jobSeqNo"))
    link = clean(item.get("jobUrl"))
    if not _DETAILS.match(link):
        link = f"job/{number}"
    place = clean(item.get("cityStateCountry") or item.get("location")) or ", ".join(
        clean(item.get(part)) for part in ("city", "state", "country") if clean(item.get(part))
    )
    return Job(
        number, clean(item["title"]), urljoin(base.rstrip("/") + "/", link), place, utc_day(item.get("postedDate"))
    )


async def company(board: str, web: Web) -> str:
    here, page = await web.get_page(f"https://{board}")
    return name_on(page, here)
