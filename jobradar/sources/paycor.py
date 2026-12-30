"""Paycor: one feed has every open job."""

from __future__ import annotations

import re
from html import unescape
from urllib.parse import urljoin
from xml.etree import ElementTree

from ..models import Job, SourceError
from ..text import clean, utc_day
from ..web import Web

NAME = "Paycor"
SITE = "https://recruitingbypaycor.com/career/"
ATOM = "{http://www.w3.org/2005/Atom}"
PAYCOR = "{http://www.newtonsoftware.com}"

_LINK = re.compile(r"\b(?:recruitingbypaycor|newton\.newtonsoftware)\.com/career/[^\s\"'<>]*?[?&;]clientId=(\w+)", re.I)


def find(text: str) -> list[str]:
    return _LINK.findall(text)


async def _feed(board: str, web: Web) -> ElementTree.Element:
    _, page = await web.get_page(f"{SITE}CareerAtomFeed.action?clientId={board}")
    try:
        return ElementTree.fromstring(page.strip())
    except ElementTree.ParseError:
        raise SourceError("Paycor sent something other than its list of jobs") from None


async def read(board: str, web: Web) -> list[Job]:
    return [_job(entry, board) for entry in (await _feed(board, web)).iter(f"{ATOM}entry")]


def _job(entry: ElementTree.Element, board: str) -> Job:
    number = clean(entry.findtext(f"{ATOM}id"))
    link = next((link.get("href") for link in entry.iter(f"{ATOM}link") if link.get("href")), "")
    place = [clean(entry.findtext(f"{PAYCOR}{part}")) for part in ("location", "state")]
    return Job(
        id=number,
        title=clean(unescape(entry.findtext(f"{ATOM}title") or "")),
        url=urljoin(SITE, link or f"JobIntroduction.action?clientId={board}&id={number}"),
        place=", ".join(part for part in place if part),
        posted=utc_day(entry.findtext(f"{ATOM}published") or entry.findtext(f"{ATOM}updated")),
    )


async def company(board: str, web: Web) -> str:
    return clean((await _feed(board, web)).findtext(f"{ATOM}generator"))
