"""A web page that shows its jobs only after running a script, so it has to be opened in Chrome."""

from __future__ import annotations

import time

from .. import pages
from ..chrome import Tab
from ..models import Job, Newest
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
        jobs = await jobs_on(tab)
        useless = 0
        while useless < USELESS and await tab.press_more(useless):
            more = await jobs_on(tab)
            if more.keys() <= jobs.keys():
                useless += 1
            jobs |= {name: job for name, job in more.items() if name not in jobs}
            if len(jobs) >= MOST_JOBS or time.monotonic() > until:
                return Newest(list(jobs.values()), len(jobs))  # there can be more
    return list(jobs.values())


async def jobs_on(tab: Tab) -> dict[str, Job]:
    jobs: dict[str, Job] = {}
    for address, html in await tab.frames():
        jobs |= {job.id: job for job in pages.find_jobs(html, address)}
    return jobs


async def company(address: str, web: Web) -> str:
    async with web.chrome.open(address) as tab:
        here, html = (await tab.frames())[0]
        return pages.company(html, here)
