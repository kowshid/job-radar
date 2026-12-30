"""Adds career pages to the list: works out how to read each one, then reads its jobs."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from html import unescape

from . import pages
from .chrome import NO_CHROME
from .links import Link, Request
from .models import Job, NoConnection, SourceError
from .sources import SOURCES, UNKNOWN, can, greenhouse
from .text import count
from .web import Web

AT_ONCE = 10


@dataclass
class Found:
    """How to read a link."""

    system: str
    board: str = ""
    jobs: list[Job] | None = None  # when they were read while finding out
    company: str = ""


@dataclass
class Outcome:
    url: str
    added: bool
    message: str
    link: Link | None = None
    readable: bool = True  # False when it was saved, but could not be read yet


async def detect(url: str, web: Web) -> Found:
    """Find out which hiring system a career page uses. Without one, see if it can be read as a web page."""
    if known := _most_mentioned(url):
        return Found(*known)
    no_connection = None
    try:
        address, page = await web.get_page(url)
    except NoConnection as error:  # maybe only because its certificate is set up badly, which browsers can handle
        no_connection, address, page = error, url, ""
    tried: dict[tuple[str, str], list[Job] | None] = {}
    if found := await _through_boards(_boards(address, page), tried, web):
        return found
    if board := await greenhouse.find_through_job(page, web):
        return Found("greenhouse", board)

    as_page = await _try_to_read("page", url, web) or [] if page else []
    try:
        async with web.chrome.open(url) as tab:
            frames = await tab.frames()
    except SourceError as error:
        if no_connection:
            raise no_connection from None
        if not as_page:
            raise (
                error if str(error) == NO_CHROME else SourceError(f"it needs a browser, and in Chrome {error}")
            ) from None
        frames = []
    # In a browser, a page can load a board from somewhere else.
    boards = [board for frame in frames for board in _boards(*frame)]
    if found := await _through_boards(boards, tried, web):
        return found
    if empty := next((board for board, jobs in tried.items() if jobs is not None), None):
        if not as_page:
            return Found(*empty, [])

    in_chrome = await _try_to_read("chrome", url, web) or [] if frames else []
    if not frames or as_page and len(in_chrome) <= len(as_page) * 1.3:
        return Found("page", "", as_page, pages.company(page, address))
    return Found("chrome", "", in_chrome, pages.company(frames[0][1], frames[0][0]))


def _boards(address: str, page: str) -> Iterator[tuple[str, str]]:
    """The boards that a page can belong to, the most likely one first."""
    if at_address := _most_mentioned(address):
        yield at_address
    for system in SOURCES:
        if can(system, "find_in_page") and (board := SOURCES[system].find_in_page(address, page)):
            yield system, board
    if in_page := _most_mentioned(unescape(page).replace("\\/", "/")):
        yield in_page


def _most_mentioned(text: str) -> tuple[str, str] | None:
    seen = Counter((system, board) for system in SOURCES if can(system, "find") for board in SOURCES[system].find(text))
    return seen.most_common(1)[0][0] if seen else None


async def _through_boards(boards, tried: dict, web: Web) -> Found | None:
    """The first board that has jobs. `tried` remembers what each one gave."""
    for system, board in boards:
        if (system, board) not in tried:
            tried[system, board] = jobs = await _try_to_read(system, board, web)
            if jobs:
                return Found(system, board, jobs)
    return None


async def _try_to_read(system: str, board: str, web: Web) -> list[Job] | None:
    """None when it can't be read, for whatever reason. Then there are other ways to try."""
    try:
        return await SOURCES[system].read(board, web)
    except Exception:
        return None


async def add(
    requests: list[Request],
    links: list[Link],
    today: date,
    web: Web,
    tell: Callable[[Outcome], None] = lambda outcome: None,
) -> list[Outcome]:
    """Add each requested link to `links`. `tell` hears what happened to it, as soon as that is known."""
    gate = asyncio.Semaphore(AT_ONCE)
    before = len(links)

    async def look(request: Request) -> Outcome:
        async with gate:
            try:
                outcome = await _look_at(request, links, today, web)
            except Exception as error:  # one odd site must never stop the others
                link = Link(
                    request.company or name_from_address(request.url), request.url, UNKNOWN, "", today.isoformat()
                )
                note = f"Saved {link.company}, but the site sent something unexpected ({type(error).__name__})."
                outcome = Outcome(request.url, True, note, link, False)
        if outcome.added:
            if known := _find(outcome.link, links):  # the same company can be in one list twice
                outcome = Outcome(request.url, False, f"Already on the list as {known.company}.", known)
            else:
                links.append(outcome.link)
        tell(outcome)
        return outcome

    outcomes = await asyncio.gather(*(look(request) for request in requests))
    links[before:] = [outcome.link for outcome in outcomes if outcome.added]  # in the order they were given
    return outcomes


async def _look_at(request: Request, links: list[Link], today: date, web: Web) -> Outcome:
    url = request.url
    if known := _find(Link(request.company, url, UNKNOWN, "", ""), links):
        return Outcome(url, False, f"Already on the list as {known.company}.", known)
    try:
        found = Found(request.system, request.board) if request.system else await detect(url, web)
    except SourceError as error:
        if error.missing:
            return Outcome(url, False, f"Not added: {error}.")
        link = Link(request.company or name_from_address(url), url, UNKNOWN, "", today.isoformat())
        return Outcome(url, True, f"Saved {link.company}, but {error}. It is tried again every night.", link, False)

    link = Link(request.company, url, found.system, found.board, today.isoformat())
    if known := _find(link, links):
        return Outcome(url, False, f"Already on the list as {known.company}.", known)

    source, readable = SOURCES[link.system], True
    try:
        jobs = found.jobs if found.jobs is not None else await source.read(link.where, web)
        note = count(getattr(jobs, "total", len(jobs)), "open job")
        if not jobs and link.system in ("page", "chrome"):
            note = "no jobs found on it now"
    except SourceError as error:
        if error.missing:
            return Outcome(url, False, f"Not added: {error}.")
        note, readable = f"the first check failed because {error}", False
    link.company = link.company or found.company or await _ask_for_name(link, web)
    return Outcome(url, True, f"Added {link.company} ({source.NAME}, {note}).", link, readable)


async def _ask_for_name(link: Link, web: Web) -> str:
    name = ""
    if can(link.system, "company"):
        try:
            name = await SOURCES[link.system].company(link.where, web)
        except Exception:  # a name is easy to change later
            pass
    return name or name_from_address(link.url, link.board)


def _find(link: Link, links: list[Link]) -> Link | None:
    for other in links:
        if other.id == link.id or other.url.rstrip("/") == link.url.rstrip("/"):
            return other
    return None


def name_from_address(url: str, board: str = "") -> str:
    """A last resort: "https://careers.acme-labs.com/jobs" becomes "Acme Labs"."""
    name = board.split("/")[1 if "ultipro" in board and "/" in board else 0].removeprefix("eu:")
    if re.search(r"\d.*\d.*\d", name):  # a code, not a name
        name = f"{url.split('//')[-1].split('/')[0]} {name[:8]}"
    elif not name or "." in name:
        parts = [
            part for part in url.split("//")[-1].split("/")[0].split(".") if part not in ("www", "careers", "jobs")
        ]
        name = parts[0] if "myworkday" in url or len(parts) < 2 else parts[-2]
    return name if " " in name else name.replace("-", " ").replace("_", " ").title()
