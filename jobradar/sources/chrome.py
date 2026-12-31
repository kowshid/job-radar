"""A web page that shows its jobs only after running a script, so it has to be opened in Chrome."""

from __future__ import annotations

import time

from .. import pages
from ..chrome import Tab
from ..models import Job, Newest, SourceError
from ..web import Web

NAME = "web page in Chrome"
MOST_JOBS = 300
MOST_SECONDS = 90
USELESS = 3  # this many buttons that bring nothing new, and then it gives up


async def read(address: str, web: Web) -> list[Job]:
    """Read the page, then press "Next" or "Load more" for as long as that brings new jobs."""
    async with web.chrome.open(address) as tab:
        until = time.monotonic() + MOST_SECONDS
        await tab.sort_by_date()
        await tab.show_most()
        shown = await jobs_on(tab)
        if not shown and any(pages.is_waiting_room(html) for _, html in await tab.frames()):
            raise SourceError(pages.PEOPLE_ONLY)
        jobs, seen, useless = dict(shown), [list(shown)], 0
        while useless < USELESS and await tab.press_more(useless):
            before, shown = shown, await jobs_on(tab)
            if list(shown) in seen:
                useless += 1
            else:
                seen.append(list(shown))
                # A list that got longer still starts with the same jobs. A few that move are only a slide show.
                add(shown, jobs, turned=len(before) >= 10 and list(shown)[: len(before)] != list(before))
            if len(jobs) >= MOST_JOBS or time.monotonic() > until:
                said = [pages.how_many(html) for _, html in await tab.frames()]
                return Newest(list(jobs.values()), max([*said, len(jobs)]))
    return list(jobs.values())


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
