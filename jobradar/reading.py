"""Reads the jobs behind a link. The first time, it finds out which hiring system the page uses."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from html import unescape
from urllib.parse import parse_qsl, unquote_plus, urlsplit

from . import pages
from .chrome import NO_CHROME, NOT_STARTED
from .links import Link
from .models import Job, Newest, NoConnection, SourceError
from .sources import SOURCES, UNKNOWN, can, greenhouse
from .text import slug
from .web import Web

# Names in an address that say which jobs to show, as in ?filter[category]=IT or ?keyword=devops
_FILTER = re.compile(
    r"filter|categor|keyword|search(?!result)|query|^q$|location|country|department|team|job_?type", re.I
)
_US = re.compile(r"\W*(?:\w*country\w*\W+)?(?:us|usa|united states(?: of america)?)\W*", re.I)


@dataclass
class Found:
    """How to read a link."""

    system: str
    board: str = ""
    jobs: list[Job] | None = None  # when they were read while finding out
    company: str = ""


async def read_link(link: Link, web: Web) -> list[Job]:
    """Every open job behind a link, or the newest ones. Fills in what is not known yet in `link`."""
    if link.system != UNKNOWN:
        try:
            jobs, name = await SOURCES[link.system].read(link.where, web), ""
        except SourceError as error:
            if not error.missing or link.system in ("page", "chrome"):
                raise
            link.system, link.board = UNKNOWN, ""  # the company has moved to another system
    if link.system == UNKNOWN:
        found = await detect(link.url, web)
        link.system, link.board, jobs, name = found.system, found.board, found.jobs, found.company
        if can(link.system, "settle"):
            with suppress(SourceError):  # reading it tells what is wrong
                link.board = await SOURCES[link.system].settle(link.board, web)
        if jobs is None:
            jobs = await SOURCES[link.system].read(link.where, web)
    if not link.company:
        link.company = tidy_name(name) or await _ask_for_name(link, web)
    return jobs


async def detect(url: str, web: Web) -> Found:
    """Find out which hiring system a career page uses. Without one, see if it can be read as a web page."""
    if known := most_mentioned(url):
        return Found(*known)
    no_connection = None
    try:
        address, page = await web.get_page(url)
    except NoConnection as error:  # maybe only because its certificate is set up badly, which browsers can handle
        no_connection, address, page = error, url, ""
    tried: dict[tuple[str, str], list[Job] | None] = {}
    filtered = _filters(url, web)

    def fits(board: tuple[str, str]) -> bool:
        """A board has all jobs of a company, and maybe even of another part of it. A link with a filter asks for some."""
        return all(value in unquote_plus(board[1]) for value in filtered)

    if found := await _through_boards(filter(fits, _boards(address, page)), tried, web):
        return found
    if not filtered and (board := await greenhouse.find_through_job(page, web)):
        return Found("greenhouse", board)

    as_page = await _try_to_read("page", url, web) or [] if page else []
    try:
        async with web.chrome.open(url) as tab:
            frames = await tab.frames()
    except SourceError as error:
        if no_connection:
            raise no_connection from None
        if not as_page:
            why = "" if str(error) in (NO_CHROME, NOT_STARTED) else "it needs a browser, but "
            raise SourceError(f"{why}{error}") from None
        frames = []
    # In a browser, a page can load a board from somewhere else.
    boards = [board for frame in frames for board in _boards(*frame)]
    if found := await _through_boards(filter(fits, boards), tried, web):
        return found
    if empty := next((board for board, jobs in tried.items() if jobs is not None), None):
        if not as_page:
            return Found(*empty, [])

    in_chrome = await _try_to_read("chrome", url, web) or [] if frames else []
    if filtered and not as_page and not in_chrome:
        if found := await _through_boards([*_boards(address, page), *boards], tried, web):
            return found
    if not frames or as_page and len(in_chrome) <= len(as_page) * 1.3:
        found = Found("page", "", as_page, pages.company(page, address))
    else:
        found = Found("chrome", "", in_chrome, pages.company(frames[0][1], frames[0][0]))
    if not filtered and (board := await _through_a_job(found.jobs, [page, *(html for _, html in frames)], tried, web)):
        return board
    return found


def _filters(url: str, web: Web) -> list[str]:
    """What the link asks for. Jobs in the US are wanted anyway."""
    asked = [value for name, value in parse_qsl(urlsplit(url).query) if _FILTER.search(name)]
    return [value for value in asked if not (web.only_us and _US.fullmatch(value))]


def _boards(address: str, page: str) -> Iterator[tuple[str, str]]:
    """The boards that a page can belong to, the most likely one first."""
    if at_address := most_mentioned(address):
        yield at_address
    for system in SOURCES:
        if can(system, "find_in_page") and (board := SOURCES[system].find_in_page(address, page)):
            yield system, board
    if in_page := most_mentioned(unescape(page).replace("\\/", "/")):
        yield in_page


def most_mentioned(text: str) -> tuple[str, str] | None:
    """The hiring system and the board that the links in a text lead to."""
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


async def _through_a_job(jobs: list[Job], shown: list[str], tried: dict, web: Web) -> Found | None:
    """The page of one job often has a button that leads to a board, and that is easier to read.

    It has to be the same list. A page can also show only some jobs of a company, and then those are wanted.
    """
    titles = {_plain(job.title) for job in jobs}
    for address in [job.url for job in jobs if not pages.is_on_the_list_only(job)][:2]:
        try:
            here, page = await web.get_page(address)
        except SourceError:
            continue
        if found := await _through_boards(_boards(here, page), tried, web):
            total = getattr(found.jobs, "total", len(found.jobs))
            same = len(titles & {_plain(job.title) for job in found.jobs})
            whole = total <= len(jobs) * 1.3 or any(pages.says_it_has(html, total) for html in shown)
            if whole and same >= (1 if isinstance(found.jobs, Newest) else 0.6 * len(titles)):
                return found
    return None


def _plain(title: str) -> str:
    """Addresses leave out accents, and add a number when a title is there twice."""
    letters = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"-\d$", "", slug(letters))


async def _try_to_read(system: str, board: str, web: Web) -> list[Job] | None:
    """None when it can't be read, for whatever reason. Then there are other ways to try."""
    try:
        return await SOURCES[system].read(board, web)
    except Exception:
        return None


async def _ask_for_name(link: Link, web: Web) -> str:
    if can(link.system, "company"):
        with suppress(Exception):  # a name is easy to type in later
            return tidy_name(await SOURCES[link.system].company(link.where, web))
    return ""


def tidy_name(name: str) -> str:
    """Only the company: "Welcome to Acme Careers" becomes "Acme"."""
    name = re.sub(r"(?i)^(?:welcome to|(?:search |view )?(?:jobs|careers|openings) (?:at|with))\s+", "", name.strip())
    name = re.sub(r"(?i)\W*\b(?:(?:ats|jobs?|careers?) )?(?:careers?|jobs?|openings|portal|site|board)\W*$", "", name)
    return name if name.endswith((" Inc.", " Co.", " Corp.", " Ltd.", " P.C.")) else name.rstrip(" .,:|-")
