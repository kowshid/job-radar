"""SmartRecruiters: 100 jobs a page, read to the last page."""

from __future__ import annotations

import re

from ..models import Job, SourceError
from ..text import clean, utc_day, with_mode
from ..web import Web, all_of

NAME = "SmartRecruiters"
PAGE = 100

_LINKS = [
    re.compile(r"\b(?:careers|jobs)\.smartrecruiters\.com/(?:oneclick-ui/company/)?([\w-]+)", re.I),
    re.compile(r"\bapi\.smartrecruiters\.com/v1/companies/([\w-]+)", re.I),
]


def find(text: str) -> list[str]:
    return [name for link in _LINKS for name in link.findall(text)]


async def _page(board: str, start: int, web: Web, **country: str) -> dict:
    data = await web.get_json(
        f"https://api.smartrecruiters.com/v1/companies/{board}/postings", limit=PAGE, offset=start, **country
    )
    if not isinstance(data, dict) or not isinstance(data.get("content"), list):
        raise SourceError("SmartRecruiters sent an unexpected answer")
    return data


def _place(item: dict) -> str:
    where = item.get("location") or {}
    parts = [clean(where.get(part)) for part in ("city", "region", "country")]
    place = clean(where.get("fullLocation")) or ", ".join(part for part in parts if part)
    return with_mode(place, "remote" if where.get("remote") else "hybrid" if where.get("hybrid") else "")


async def read(board: str, web: Web) -> list[Job]:
    first, country = await _page(board, 0, web), {}
    if web.only_us and int(first.get("totalFound") or 0) > PAGE:  # some have thousands in other countries
        country = {"country": "us"}
        first = await _page(board, 0, web, **country)
    total = int(first.get("totalFound") or 0)
    if not total and not country:
        # SmartRecruiters gives the same empty answer for a company that doesn't exist.
        raise SourceError("SmartRecruiters shows no jobs under this name, so check the link", missing=True)
    rest = await all_of(_page(board, start, web, **country) for start in range(PAGE, total, PAGE))
    jobs: dict[str, Job] = {}
    for page in [first, *rest]:
        for item in page["content"]:
            jobs[str(item["id"])] = Job(
                id=str(item["id"]),
                title=clean(item.get("name")),
                url=f"https://jobs.smartrecruiters.com/{board}/{item['id']}",
                place=_place(item),
                posted=utc_day(item.get("releasedDate")),
            )
    return list(jobs.values())


async def company(board: str, web: Web) -> str:
    page = await _page(board, 0, web)
    return clean((page["content"][0].get("company") or {}).get("name")) if page["content"] else ""
