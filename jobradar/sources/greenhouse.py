"""Greenhouse: one request returns every open job, with the time it was first published."""

from __future__ import annotations

import re

from ..models import Job, SourceError
from ..text import clean, utc_day
from ..web import Web

NAME = "Greenhouse"
API = "https://boards-api.greenhouse.io/v1/boards"

_LINKS = [
    re.compile(r"greenhouse\.io/embed/job_(?:board|app)(?:/js)?\?(?:[^\"'\s<>]*?[&;])?for=([\w-]+)", re.I),
    re.compile(r"boards-api(?:\.eu)?\.greenhouse\.io/v1/boards/([\w-]+)", re.I),
    re.compile(r"\b(?:job-)?boards(?:\.eu)?\.greenhouse\.io/(?!embed\b|v1\b)([\w-]+)", re.I),
]
_JOB_ON_OWN_SITE = re.compile(r"[?&;]gh_jid=(\d+)")


def find(text: str) -> list[str]:
    return [board.lower() for link in _LINKS for board in link.findall(text)]


async def find_through_job(page: str, web: Web) -> str | None:
    """Many companies show Greenhouse jobs on their own site and hide the board's name.

    Their job links still carry a Greenhouse job number (gh_jid), and Greenhouse redirects
    that number to an address that has the board's name in it.
    """
    job = _JOB_ON_OWN_SITE.search(page)
    if not job:
        return None
    try:
        address, html = await web.get_page(f"https://boards.greenhouse.io/embed/job_app?token={job[1]}")
    except SourceError:
        return None
    boards = find(address) or find(html)
    return boards[0] if boards else None


async def read(board: str, web: Web) -> list[Job]:
    data = await web.get_json(f"{API}/{board}/jobs")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise SourceError("Greenhouse sent an unexpected answer")
    return [
        Job(
            id=str(item["id"]),
            title=clean(item.get("title")),
            url=item.get("absolute_url") or f"https://job-boards.greenhouse.io/{board}/jobs/{item['id']}",
            place=clean((item.get("location") or {}).get("name")),
            posted=utc_day(item.get("first_published")),
        )
        for item in data["jobs"]
    ]


async def company(board: str, web: Web) -> str:
    data = await web.get_json(f"{API}/{board}")
    return clean(data.get("name")) if isinstance(data, dict) else ""
