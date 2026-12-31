"""Eightfold: newest jobs first, 10 at a time. It runs on the company's own address."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from ..models import Job, Newest, SourceError
from ..text import clean, utc_day, with_mode
from ..web import Web, all_of

NAME = "Eightfold"
MOST = 100
US = "United States"

_SIGNS = ("eightfold", "vscdn.net", "pcsx")
_OWNERS = (
    re.compile(r"_EF_GROUP_ID\W+([\w-]+(?:\.[\w-]+)+)"),
    re.compile(r"\bdomain[\"']?\s*[=:]\s*[\"']?([\w-]+(?:\.[\w-]+)+)"),
)


def find_in_page(address: str, page: str) -> str | None:
    """A board is the address of the site and the company's own domain. What was searched for stays in it."""
    parts = urlsplit(address)
    if not any(sign in page for sign in _SIGNS):
        return None
    named = (owner.search(f"{parts.query} {page}") for owner in _OWNERS)
    owner = next((found[1] for found in named if found), ".".join(parts.netloc.split(".")[-2:]))
    kept = [(name, value) for name, value in parse_qsl(parts.query) if name in ("query", "location")]
    return f"{parts.netloc}/{owner}".lower() + (f"?{urlencode(kept)}" if kept else "")


async def _page(board: str, start: int, web: Web, country: str = "") -> dict:
    """Ten jobs, and how many there are."""
    parts = urlsplit(f"https://{board}")
    words = {"query": "", "location": country, **dict(parse_qsl(parts.query))}
    asked = {"domain": parts.path[1:], **words, "start": start, "sort_by": "timestamp"}
    try:
        answer = await web.get_json(f"https://{parts.netloc}/api/pcsx/search", **asked)
        data = answer["data"]
    except (SourceError, KeyError, TypeError):  # the older kind of site
        data = await web.get_json(f"https://{parts.netloc}/api/apply/v2/jobs", **asked, num=10)
    if not isinstance(data, dict) or not isinstance(data.get("positions"), list):
        raise SourceError("Eightfold sent an unexpected answer")
    return data


async def read(board: str, web: Web) -> list[Job]:
    first, country = await _page(board, 0, web), ""
    if web.only_us and _total(first) > MOST and "location=" not in board:
        here = await _page(board, 0, web, US)
        if _total(here):
            first, country = here, US
    step, total = max(len(first["positions"]), 1), _total(first)
    rest = await all_of(_page(board, start, web, country) for start in range(step, min(total, MOST), step))
    jobs = {job.id: job for page in [first, *rest] for job in map(_job(board), page["positions"])}
    if total and not jobs:
        raise SourceError(f"the site says it has {total} jobs but shows none")
    return Newest(list(jobs.values()), total) if total > len(jobs) else list(jobs.values())


def _total(page: dict) -> int:
    return int(page.get("count") or 0)


def _job(board: str):
    site = f"https://{board.split('/')[0]}"

    def job(item: dict) -> Job:
        places = item.get("locations") or [item.get("location")]
        address = item.get("canonicalPositionUrl") or item.get("positionUrl") or f"/careers/job/{item['id']}"
        seconds = item.get("postedTs") or item.get("t_create")
        return Job(
            id=str(item["id"]),
            title=clean(item.get("name")),
            url=urljoin(site, address),
            place=with_mode(
                "; ".join(clean(place) for place in places if place),
                str(item.get("workLocationOption") or item.get("work_location_option") or "").split("_")[0],
            ),
            posted=utc_day(int(seconds) * 1000) if seconds else None,
        )

    return job
