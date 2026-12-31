"""A web page that shows its jobs only after running a script, so it has to be opened in Chrome."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .. import pages
from ..chrome import Tab
from ..models import Job, Newest, SourceError, TooHeavy
from ..web import Web

NAME = "web page in Chrome"
MOST_JOBS = 300
MOST_SECONDS = 90
USELESS = 3  # this many buttons that bring nothing new, and then it gives up


@dataclass
class Found:
    jobs: dict[str, Job] = field(default_factory=dict)
    total: int = 0  # what the page says, if it does
    whole: bool = False  # whether the end of the list was reached


async def read(address: str, web: Web) -> list[Job]:
    """Read the page, then press "Next" or "Load more" for as long as that brings new jobs."""
    found = Found()
    try:
        await _read(address, web, found)
    except TooHeavy:
        found = Found()
        async with web.chrome.alone():
            try:
                await _read(address, web, found)
            except TooHeavy:
                if not found.jobs:
                    raise
    jobs = list(found.jobs.values())
    return jobs if found.whole else Newest(jobs, max(found.total, len(jobs)))


async def _read(address: str, web: Web, found: Found) -> None:
    async with web.chrome.open(address) as tab:
        until = time.monotonic() + MOST_SECONDS
        await tab.sort_by_date()
        await tab.show_most()
        shown = await jobs_on(tab)
        texts = [html for _, html in await tab.frames()]
        if not shown and any(map(pages.is_waiting_room, texts)):
            raise SourceError(pages.PEOPLE_ONLY)
        found.jobs, found.total = dict(shown), max(map(pages.how_many, texts), default=0)
        seen, useless = [list(shown)], 0
        while useless < USELESS and await tab.press_more(useless):
            before, shown = shown, await jobs_on(tab)
            if list(shown) in seen:
                useless += 1
            else:
                seen.append(list(shown))
                # A list that got longer still starts with the same jobs. A few that move are only a slide show.
                add(shown, found.jobs, turned=len(before) >= 10 and list(shown)[: len(before)] != list(before))
            if len(found.jobs) >= MOST_JOBS or time.monotonic() > until:
                return
        found.whole = True


def add(shown: dict[str, Job], jobs: dict[str, Job], turned: bool) -> None:
    """Add the jobs that are shown now. On the next page of a list, the same title without a link is another job."""
    for name, job in shown.items():
        if turned and pages.is_on_the_list_only(job):
            pages.name_job(job, jobs)
            jobs[job.id] = job
        else:
            jobs.setdefault(name, job)


async def jobs_on(tab: Tab) -> dict[str, Job]:
    jobs: dict[str, Job] = {}
    for address, html in await tab.frames():
        jobs |= {job.id: job for job in pages.find_jobs(html, address)}
    return jobs


async def company(address: str, web: Web) -> str:
    async with web.chrome.open(address) as tab:
        here, html = (await tab.frames())[0]
        return pages.company(html, here)
