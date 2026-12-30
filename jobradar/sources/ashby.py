"""Ashby: one request returns every open job, with the time it was published."""

from __future__ import annotations

import re
from urllib.parse import quote, unquote

from ..models import Job, SourceError
from ..text import clean, utc_day, with_mode
from ..web import Web

NAME = "Ashby"

_LINKS = [
    re.compile(r"\bjobs\.ashbyhq\.com/([\w.%-]+)", re.I),
    re.compile(r"\bapi\.ashbyhq\.com/posting-api/job-board/([\w.%-]+)", re.I),
]


def find(text: str) -> list[str]:
    return [unquote(name) for link in _LINKS for name in link.findall(text)]


def _place(item: dict) -> str:
    return with_mode(clean(item.get("location")), "remote" if item.get("isRemote") else item.get("workplaceType"))


async def read(board: str, web: Web) -> list[Job]:
    data = await web.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{quote(board)}")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise SourceError("Ashby sent an unexpected answer")
    return [
        Job(
            id=str(item["id"]),
            title=clean(item.get("title")),
            url=item.get("jobUrl") or f"https://jobs.ashbyhq.com/{quote(board)}/{item['id']}",
            place=_place(item),
            posted=utc_day(item.get("publishedAt")),
        )
        for item in data["jobs"]
        if item.get("isListed") is not False
    ]


async def company(board: str, web: Web) -> str:
    return ""
