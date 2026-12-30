"""Opens pages in Google Chrome, for sites that only show their jobs after running a script.

It is a plain Chrome without a window. It does not hide that it is run by a program, so a site
that doesn't want that can say no. Such a site is listed under "Could not check".
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from playwright.async_api import Browser, Error, Page, async_playwright
from playwright.async_api import TimeoutError as TooSlow

from .models import SourceError, bad_answer
from .pages import PEOPLE_ONLY, is_waiting_room

TABS = 4  # pages open at the same time
SECONDS = 45  # the longest wait for a page to answer
WAITING_ROOM = 30  # seconds to wait when a site puts a check before its page
LONGEST = 240  # seconds for everything that is done with one page
CHROMES = (
    {"channel": "chrome", "chromium_sandbox": True},  # the Chrome that is on the computer
    {"chromium_sandbox": True},  # the one from `python -m playwright install chromium`
    {"channel": "chrome", "chromium_sandbox": False},  # some servers can't use Chrome's sandbox
)
NO_CHROME = "this page needs Google Chrome, and it is not on this computer"

# Asks for the newest jobs first, on sites that let people choose.
SORT = """() => {
  const words = /^(?:sort by:? )?(?:newest(?: first| to oldest)?|most recent|latest|date posted|posted date|posting date|(?:post(?:ed|ing) )?date \\(?(?:newest|new to old|desc).*)$/i;
  for (const list of document.querySelectorAll("select")) {
    const option = [...list.options].find(option => words.test(option.text.trim()));
    if (option && !option.selected) {
      list.value = option.value;
      list.dispatchEvent(new Event("input", { bubbles: true }));
      list.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    }
  }
  for (const choice of document.querySelectorAll("input[type=radio]")) {
    const name = choice.labels?.[0]?.innerText || choice.getAttribute("aria-label") || choice.parentElement.parentElement?.innerText || "";
    if (words.test(name.trim()) && !choice.checked) {
      choice.click();
      return true;
    }
  }
  return false;
}"""

# Presses the button for more jobs. `skip` is how many such buttons brought nothing before.
PRESS = """skip => {
  const words = /^(?:(?:load|show|view|see) more(?: (?:jobs|results|openings|positions|roles|opportunities))?|more (?:jobs|results|openings|positions|listings)|(?:go to |view )?(?:the )?next(?: (?:page|results)\\b.*)?)\\W*$/i;
  const visible = item => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== "hidden";
  const off = item => item.disabled || item.getAttribute("aria-disabled") === "true" || /\\bdisabled\\b/.test(item.className + " " + (item.parentElement?.className ?? ""));
  const names = item => [item.innerText, item.getAttribute("aria-label"), item.title, item.value];
  const found = [...document.querySelectorAll("button, a, [role=button], input[type=button]")]
    .filter(item => names(item).some(name => words.test((name ?? "").toString().trim())) && visible(item) && !off(item));
  found.reverse();
  found[skip]?.click();
  return found.length > skip;
}"""

# Scrolls to the end and says how long the page is now.
GROW = "() => { scrollTo(0, document.documentElement.scrollHeight); return document.body?.innerText.length ?? 0 }"


class Chrome:
    def __init__(self) -> None:
        self._playwright = None
        self._browser: Browser | None = None
        self._starting = asyncio.Lock()
        self._tabs = asyncio.Semaphore(TABS)

    async def close(self) -> None:
        with suppress(Error):
            if self._browser:
                await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        self._browser = self._playwright = None

    async def _start(self) -> Browser:
        async with self._starting:
            if self._browser and self._browser.is_connected():
                return self._browser
            self._playwright = self._playwright or await async_playwright().start()
            for options in CHROMES:
                if not options["chromium_sandbox"] and not (os.environ.get("CI") or os.geteuid() == 0):
                    continue
                with suppress(Error):
                    self._browser = await self._playwright.chromium.launch(
                        args=["--blink-settings=imagesEnabled=false"], **options
                    )
                    return self._browser
            raise SourceError(NO_CHROME)

    @asynccontextmanager
    async def open(self, address: str, answers: list | None = None) -> AsyncIterator[Tab]:
        """Use it as `async with chrome.open(address) as tab:`. Everything the page loads is added to `answers`."""
        async with self._tabs:
            browser = await self._start()
            try:
                async with asyncio.timeout(LONGEST):
                    page = await browser.new_page(locale="en-US")
                    try:
                        tab = Tab(page)
                        if answers is not None:
                            page.on("response", answers.append)
                        await tab.go_to(address)
                        yield tab
                    finally:
                        with suppress(Error):
                            await page.close()
            except (TimeoutError, TooSlow):
                raise SourceError("the page took too long in Chrome") from None
            except Error:
                raise SourceError("Chrome could not open the page") from None


class Tab:
    def __init__(self, page: Page):
        self._page = page
        page.set_default_timeout(SECONDS * 1000)

    async def go_to(self, address: str) -> None:
        answer = await self._page.goto(address, wait_until="domcontentloaded")
        if answer and answer.status >= 400:
            raise bad_answer(answer.status)
        await self._settle()
        until = time.monotonic() + WAITING_ROOM  # some sites let a browser in after a few seconds
        while is_waiting_room(await self._html()):
            if time.monotonic() > until:
                raise SourceError(PEOPLE_ONLY)
            await self._page.wait_for_timeout(1000)
            await self._settle()

    async def _html(self) -> str:
        with suppress(Error):  # it is just moving on to the next page
            return await self._page.content()
        return ""

    async def frames(self) -> list[tuple[str, str]]:
        """The address and the HTML of the page, and of every page inside it."""
        found = []
        for frame in self._page.frames:
            with suppress(Error):
                if frame.url.startswith("http"):
                    found.append((frame.url, await frame.content()))
        return found

    async def sort_by_date(self) -> bool:
        for frame in self._page.frames:
            with suppress(Error):
                if await frame.evaluate(SORT):
                    await self._settle()
                    return True
        return False

    async def press_more(self, skip: int = 0) -> bool:
        """Press "Next" or "Load more". False when there is no such button."""
        for frame in self._page.frames:
            with suppress(Error):
                if await frame.evaluate(PRESS, skip):
                    await self._settle(5)
                    return True
        return False

    async def _settle(self, seconds: int = 12) -> None:
        """Wait until the page stops growing. Some pages load more when they are scrolled down."""
        with suppress(TooSlow):
            await self._page.wait_for_load_state("networkidle", timeout=seconds * 1000)
        size, now = -1, 0
        for _ in range(8):
            with suppress(Error):
                now = await self._page.evaluate(GROW)
            if now == size:
                return
            size = now
            await self._page.wait_for_timeout(700)
