"""Paylocity: the page of a company carries the full list as data."""

from __future__ import annotations

import json
import re

from ..hidden import page_title
from ..models import Job, SourceError
from ..text import clean, utc_day, with_mode
from ..web import Web

NAME = "Paylocity"
SITE = "https://recruiting.paylocity.com/Recruiting/Jobs"

_CODE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_LINK = re.compile(rf"\brecruiting\.paylocity\.com/recruiting/(?:jobs/All|v\d/api/feed/jobs)/({_CODE})", re.I)


def find(text: str) -> list[str]:
    return [code.lower() for code in _LINK.findall(text)]


async def read(board: str, web: Web) -> list[Job]:
    _, page = await web.get_page(f"{SITE}/All/{board}")
    start = page.find("{", page.find("window.pageData"))
    try:
        data, _ = json.JSONDecoder().raw_decode(page, start if "window.pageData" in page else len(page))
        items = data["Jobs"]
    except (ValueError, KeyError, TypeError):
        raise SourceError("Paylocity shows no list of jobs under this link") from None
    return [
        Job(
            id=str(item["JobId"]),
            title=clean(item.get("JobTitle")),
            url=f"{SITE}/Details/{item['JobId']}",
            place=_place(item),
            posted=utc_day(item.get("PublishedDate")),
        )
        for item in items or []
    ]


def _place(item: dict) -> str:
    where = item.get("JobLocation") or {}
    place = ", ".join(clean(where.get(part)) for part in ("City", "State") if clean(where.get(part)))
    return with_mode(place or clean(item.get("LocationName")), "remote" if item.get("IsRemote") else "")


async def company(board: str, web: Web) -> str:
    _, page = await web.get_page(f"{SITE}/All/{board}")
    return re.sub(r"\s*-\s*(?:Job Opportunities|Careers|Jobs)$", "", page_title(page))
