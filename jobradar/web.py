"""A polite web client: few requests at a time per site, and patience when a site is busy."""

from __future__ import annotations

import asyncio
import copy
import json
import random
import socket
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Iterable
from typing import Any
from urllib.parse import urlsplit

import httpx

from .chrome import Chrome
from .models import NoConnection, SourceError, bad_answer

TRIES = 4
BUSY = {408, 425, 429, 500, 502, 503, 504}
LONGEST_WAIT = 60  # seconds

# How a site is asked for its pages, in seconds. When it says that it is too much, everything takes twice as long.
AT_ONCE = 4
GAP, LONGEST_GAP = 0.25, 8.0  # between two requests
REST = 10.0  # after the site said it
# When it says so again and again, or wants a longer rest than this, it is left alone until the next run.
MOST_REFUSED = 5
LONGEST_REST = 300
# Workday refuses everything for a long time after too many requests. So it gets one at a time from the start.
STRICT = {"myworkdayjobs.com", "myworkdaysite.com"}
STRICT_GAP = 3.0
HEADERS = {
    "User-Agent": "job-radar/1.0 (personal job alert, reads each site once a day)",
    "Accept-Language": "en-US,en;q=0.8",
}


class Pace:
    """How fast the requests to one site can follow each other. All of them share it."""

    def __init__(self, site: str, pause: float, strict: bool = False):
        self.gate = asyncio.Semaphore(1 if strict else AT_ONCE)
        self._site, self._pause = site, pause
        self._gap = (STRICT_GAP if strict else GAP) * pause
        self._free = 0.0  # when the next request can start
        self._slower = 0.0  # when it last got slower
        self._refused = 0  # how many more times it refused than it answered
        self._given_up = False

    async def turn(self) -> float:
        """Wait until the site can take the next request. Returns the time."""
        while True:
            if self._given_up:
                raise bad_answer(429)
            rest = self._free - time.monotonic()
            if rest <= 0:
                break
            await asyncio.sleep(rest)
        now = time.monotonic()
        self._free = now + self._gap
        return now

    def answered(self) -> None:
        self._refused = max(self._refused - 1, 0)

    def refused(self, sent: float, asked: float | None) -> None:
        """The site wants fewer requests. The ones that were already on their way then don't count again."""
        if sent < self._slower or self._given_up:
            return
        now = time.monotonic()
        rest = asked or min(REST * 2**self._refused, LONGEST_WAIT) * self._pause
        self._refused += 1
        self._gap = min(self._gap * 2, LONGEST_GAP * self._pause)
        self._slower, self._free = now, now + rest
        self._given_up = self._refused == MOST_REFUSED or rest > LONGEST_REST
        then = "It is left alone until the next run." if self._given_up else f"Waiting {rest:.0f} seconds."
        print(f"{self._site} asks for fewer requests. {then}", file=sys.stderr, flush=True)


class Web:
    """Use it as `async with Web() as web:`."""

    def __init__(
        self,
        total: int = 30,
        pause: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
        only_us: bool = False,
    ):
        # Some sites have so many jobs that only the newest are read. Those can be asked for their jobs in the US.
        self.only_us = only_us
        self._options = {
            "headers": HEADERS,
            "timeout": httpx.Timeout(45, connect=15),
            "limits": httpx.Limits(max_connections=total + 10, max_keepalive_connections=total + 10),
            "follow_redirects": True,
            "transport": transport,
        }
        self._client = httpx.AsyncClient(**self._options)
        self._total = asyncio.Semaphore(total)
        self._paces: dict[str, Pace] = {}
        self._pause = pause
        self.requests: Counter[str] = Counter()  # how many went to each site
        self.chrome = Chrome()  # starts when it is first needed

    async def __aenter__(self) -> Web:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()
        await self.chrome.close()

    def session(self) -> Session:
        """A client with cookies of its own, for sites that hand out a key first: `async with web.session() as own:`"""
        own = copy.copy(self)
        own._client = httpx.AsyncClient(**self._options)
        return Session(own)

    def cookie(self, part_of_name: str) -> str:
        """The value of the first cookie with this in its name, or ""."""
        return next(
            (cookie.value or "" for cookie in self._client.cookies.jar if part_of_name in cookie.name.lower()), ""
        )

    async def get_json(self, url: str, headers: dict[str, str] | None = None, **params: Any) -> Any:
        headers = {"Accept": "application/json", **(headers or {})}
        return _as_json(await self._send("GET", url, params=params or None, headers=headers))

    async def post_json(self, url: str, body: dict, headers: dict[str, str] | None = None) -> Any:
        headers = {"Accept": "application/json", **(headers or {})}
        return _as_json(await self._send("POST", url, json=body, headers=headers))

    async def get_page(self, url: str) -> tuple[str, str]:
        """Return the address the page ended up at, and its HTML."""
        response = await self._send("GET", url, headers={"Accept": "text/html,*/*;q=0.5"})
        kind = response.headers.get("Content-Type", "text/html").lower()
        if not any(word in kind for word in ("html", "xml", "text/plain")):
            raise SourceError(f"the link leads to a file ({kind.split(';')[0]}), not to a page")
        return str(response.url), response.text

    async def _send(self, method: str, url: str, **options: Any) -> httpx.Response:
        site = urlsplit(url).netloc.lower()
        pace = self._pace(site)
        problem = SourceError("the site did not answer")
        attempt = 0
        while True:
            wait = None
            try:
                async with pace.gate:
                    sent = await pace.turn()
                    async with self._total:
                        self.requests[site] += 1
                        response = await self._client.request(method, url, **options)
            except (httpx.InvalidURL, httpx.UnsupportedProtocol):
                raise SourceError("this is not a web address", missing=True) from None
            except httpx.TimeoutException:
                problem = NoConnection("the site took too long to answer")
            except httpx.TooManyRedirects:
                raise SourceError("the page keeps redirecting") from None
            except httpx.TransportError as error:
                if _no_such_site(error):
                    raise SourceError("there is no website at this address", missing=True) from None
                problem = NoConnection("could not connect to the site")
            else:
                problem, wait = bad_answer(response.status_code), _asked_wait(response)
                if response.status_code == 429:
                    pace.refused(sent, wait)
                    continue
                pace.answered()
                if response.status_code < 400:
                    return response
                if response.status_code not in BUSY:
                    raise problem
                wait = min(wait, LONGEST_WAIT) if wait else None
            attempt += 1
            if attempt == TRIES:
                raise problem
            if wait is None:
                wait = self._pause * 3 ** (attempt - 1) * random.uniform(0.7, 1.3)
            await asyncio.sleep(wait)

    def _pace(self, site: str) -> Pace:
        """A hiring system counts the requests to all of its customers together. So acme.wd5.myworkdayjobs.com
        shares its pace with every other name in front of wd5.myworkdayjobs.com."""
        shared = site.split(".", 1)[1] if site.count(".") > 1 else site
        if shared not in self._paces:
            self._paces[shared] = Pace(shared, self._pause, ".".join(site.split(".")[-2:]) in STRICT)
        return self._paces[shared]


class Session:
    """Closes the extra client of `Web.session` again."""

    def __init__(self, web: Web):
        self._web = web

    async def __aenter__(self) -> Web:
        return self._web

    async def __aexit__(self, *_: object) -> None:
        await self._web._client.aclose()


def _no_such_site(error: BaseException | None) -> bool:
    while error:
        if isinstance(error, socket.gaierror) and error.errno == socket.EAI_NONAME:
            return True
        error = error.__cause__ or error.__context__
    return False


def _asked_wait(response: httpx.Response) -> float | None:
    """Some busy sites say how many seconds to wait."""
    value = response.headers.get("Retry-After", "")
    return float(value) if value.isdigit() else None


def _as_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise SourceError("the site sent something other than job data") from None


async def all_of(work: Iterable[Awaitable[Any]]) -> list[Any]:
    """Run things side by side. If one fails, stop the others and pass the failure on."""
    tasks = [asyncio.ensure_future(item) for item in work]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
