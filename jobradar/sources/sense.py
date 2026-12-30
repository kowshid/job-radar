"""Sense (Skillate): the page of a company has its ten newest jobs inside it, and says how many there are."""

from __future__ import annotations

import json
import re

from ..models import Job, Newest, SourceError
from ..text import clean, utc_day
from ..web import Web

NAME = "Sense"

_LINK = re.compile(r"\b([\w-]+)\.sensehq\.com/careers\b", re.I)
_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def find(text: str) -> list[str]:
    return [name.lower() for name in _LINK.findall(text)]


async def _page(board: str, web: Web) -> dict:
    _, html = await web.get_page(f"https://{board}.sensehq.com/careers")
    try:
        return json.loads(_DATA.search(html)[1])["props"]["pageProps"]
    except (TypeError, ValueError, KeyError):
        raise SourceError("Sense shows no list of jobs under this link") from None


async def read(board: str, web: Web) -> list[Job]:
    data = (await _page(board, web)).get("jobsData") or {}
    jobs = [
        Job(
            id=str(row["id"]),
            title=clean(row.get("title")),
            url=f"https://{board}.sensehq.com/careers/jobs/{row['id']}",
            place=clean(row.get("location")),
            posted=utc_day(int(row["created_on"])) if row.get("created_on") else None,
        )
        for row in data.get("rows") or []
    ]
    total = int(data.get("count") or 0)
    if total and not jobs:
        raise SourceError(f"the site says it has {total} jobs but shows none")
    return Newest(jobs, total) if total > len(jobs) else jobs


async def company(board: str, web: Web) -> str:
    return clean(((await _page(board, web)).get("organization") or {}).get("name"))
