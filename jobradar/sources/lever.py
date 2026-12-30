"""Lever: one request returns every open job, with the time it was created."""

from __future__ import annotations

import re

from ..models import Job, SourceError
from ..text import clean, utc_day, with_mode
from ..web import Web

NAME = "Lever"

_LINKS = [
    re.compile(r"\bjobs\.(eu\.)?lever\.co/([\w.-]+)", re.I),
    re.compile(r"\bapi\.(eu\.)?lever\.co/v0/postings/([\w.-]+)", re.I),
]


def find(text: str) -> list[str]:
    """Companies on Lever's European servers get "eu:" in front of the name."""
    return [("eu:" if europe else "") + name for link in _LINKS for europe, name in link.findall(text)]


def _address(board: str) -> str:
    server, name = ("api.eu.lever.co", board[3:]) if board.startswith("eu:") else ("api.lever.co", board)
    return f"https://{server}/v0/postings/{name}"


def _place(item: dict) -> str:
    where = item.get("categories") or {}
    places = where.get("allLocations") or [where.get("location")]
    return with_mode("; ".join(clean(place) for place in places if place), item.get("workplaceType"))


async def read(board: str, web: Web) -> list[Job]:
    data = await web.get_json(_address(board), mode="json")
    if not isinstance(data, list):
        raise SourceError("Lever sent an unexpected answer")
    return [
        Job(
            id=str(item["id"]),
            title=clean(item.get("text")),
            url=item.get("hostedUrl") or f"https://jobs.lever.co/{board.removeprefix('eu:')}/{item['id']}",
            place=_place(item),
            posted=utc_day(item.get("createdAt")),
        )
        for item in data
    ]


async def company(board: str, web: Web) -> str:
    return ""
