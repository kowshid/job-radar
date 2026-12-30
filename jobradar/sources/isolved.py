"""isolved Hire, which is also called ApplicantPro."""

from __future__ import annotations

import re

from ..hidden import page_title
from ..models import Job, SourceError
from ..text import clean, with_mode, written_day
from ..web import Web

NAME = "isolved"

_LINK = re.compile(r"\b(?!www\.)([\w-]+\.(?:isolvedhire|applicantpro)\.com)\b", re.I)
_NUMBER = re.compile(r"\bdomain_?id[\"']?\s*[:=]\s*[\"']?(\d+)", re.I)


def find(text: str) -> list[str]:
    return [host.lower() for host in _LINK.findall(text)]


async def read(board: str, web: Web) -> list[Job]:
    _, page = await web.get_page(f"https://{board}/jobs/")
    number = _NUMBER.search(page)
    if not number:
        raise SourceError("isolved shows no jobs under this link")
    data = await web.get_json(f"https://{board}/core/jobs/{number[1]}", getParams="{}")
    items = (data.get("data") or {}).get("jobs") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise SourceError("isolved sent an unexpected answer")
    return [
        Job(
            id=str(item["id"]),
            title=clean(item.get("title")),
            url=f"https://{board}/jobs/{item['id']}",
            place=_place(item),
            posted=written_day(item.get("startDateRef")),
        )
        for item in items
    ]


def _place(item: dict) -> str:
    parts = [clean(item.get("city")), clean(item.get("abbreviation") or item.get("stateName"))]
    place = ", ".join(part for part in parts if part) or clean(item.get("jobLocation"))
    return with_mode(place, clean(item.get("workplaceType")))


async def company(board: str, web: Web) -> str:
    _, page = await web.get_page(f"https://{board}/jobs/")
    return re.sub(r"(?i)^(?:job listings|jobs|careers)\s*(?:-|at)\s*|\s*-?\s*(?:jobs|careers)$", "", page_title(page))
