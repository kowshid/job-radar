"""A polite web client: few requests at a time per site, and patience when a site is busy."""

from __future__ import annotations

import asyncio
import copy
import json
import random
import socket
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Iterable
from typing import Any
from urllib.parse import urlsplit

import httpx

from .chrome import Chrome
from .models import NoConnection, SourceError, bad_answer

TRIES = 4
TRIES_WHEN_ASKED = 7  # when the site itself asks to come back later
BUSY = {408, 425, 429, 500, 502, 503, 504}
LONGEST_WAIT = 60  # seconds
HEADERS = {
    "User-Agent": "job-radar/1.0 (personal job alert, reads each site once a day)",
    "Accept-Language": "en-US,en;q=0.8",
}


class Web:
    """Use it as `async with Web() as web:`."""

    def __init__(
        self,
        per_site: int = 4,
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
        self._sites: dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(per_site))
        self._pause = pause
        self._quiet: dict[str, float] = {}  # sites that asked for fewer requests, and until when to leave them alone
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
        problem = SourceError("the site did not answer")
        tries, attempt = TRIES, 0
        while True:
            wait = None
            while (rest := self._quiet.get(site, 0) - time.monotonic()) > 0:
                await asyncio.sleep(rest)
            try:
                async with self._sites[site], self._total:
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
                if response.status_code < 400:
                    return response
                problem = bad_answer(response.status_code)
                if response.status_code not in BUSY:
                    raise problem
                wait = _asked_wait(response)
                if response.status_code == 429:  # then everything that goes to this site has to wait
                    wait = wait or min(10 * 2**attempt, LONGEST_WAIT) * self._pause
                    self._quiet[site] = time.monotonic() + wait
                    tries = TRIES_WHEN_ASKED
            attempt += 1
            if attempt == tries:
                raise problem
            if wait is None:
                wait = self._pause * 3 ** (attempt - 1) * random.uniform(0.7, 1.3)
            await asyncio.sleep(wait)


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
    return min(float(value), LONGEST_WAIT) if value.isdigit() else None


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
