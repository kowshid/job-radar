"""Zoho Recruit: the page carries the full list as data."""

from __future__ import annotations

import json
import re

from selectolax.lexbor import LexborHTMLParser

from ..models import Job, SourceError
from ..text import clean, utc_day, with_mode, written_day
from ..web import Web

NAME = "Zoho Recruit"

_LINK = re.compile(r"\b([\w-]+\.zohorecruit\.(?:com|eu|in|ca|com\.au))/jobs/([\w-]+)", re.I)


def find(text: str) -> list[str]:
    return [f"{host.lower()}/jobs/{portal}" for host, portal in _LINK.findall(text)]


def find_in_page(address: str, page: str) -> str | None:
    """Companies can also show it on their own address."""
    path = re.match(r"https?://([^/]+/jobs/[\w-]+)", address)
    return path[1] if path and _data(page, "jobs") is not None else None


def _data(page: str, name: str) -> object:
    box = LexborHTMLParser(page).css_first(f"input#{name}")
    try:
        return json.loads(box.attributes.get("value") or "") if box else None
    except ValueError:
        return None


async def read(board: str, web: Web) -> list[Job]:
    _, page = await web.get_page(f"https://{board}")
    items = _data(page, "jobs")
    if not isinstance(items, list):
        raise SourceError("Zoho Recruit shows no list of jobs under this link")
    return [
        Job(
            id=str(item["id"]),
            title=clean(item.get("Posting_Title") or item.get("Job_Opening_Name")),
            url=f"https://{board}/{item['id']}",
            place=_place(item),
            posted=utc_day(item.get("Date_Opened")) or written_day(item.get("Date_Opened")),
        )
        for item in items
        if item.get("Publish") is not False
    ]


def _place(item: dict) -> str:
    parts = [clean(item.get(part)) for part in ("City", "State", "Country")]
    return with_mode(", ".join(part for part in parts if part), "remote" if item.get("Remote_Job") is True else "")


async def company(board: str, web: Web) -> str:
    _, page = await web.get_page(f"https://{board}")
    about = _data(page, "meta")
    about = about.get("org_info") if isinstance(about, dict) else None
    return clean(about.get("company_name") or about.get("org_name")) if isinstance(about, dict) else ""
