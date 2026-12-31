"""Opens pages in Google Chrome, for sites that only show their jobs after running a script.

It is a plain Chrome without a window. It does not hide that it is run by a program, so a site
that doesn't want that can say no. Such a site is listed under "Could not check".

Chrome takes most of the memory of the nightly run. So it opens few pages at a time, tidies up before it turns
to the next part of a list, and is closed whenever no page needs it.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from typing import Any

from playwright.async_api import Browser, Error, Locator, Page, async_playwright
from playwright.async_api import TimeoutError as TooSlow

from .models import SourceError, TooHeavy, bad_answer
from .pages import PEOPLE_ONLY, is_waiting_room

TABS = 2  # pages open at the same time. `alone` counts on this number
SMALLER = [  # what makes Chrome take less memory
    "--blink-settings=imagesEnabled=false",
    "--disable-gpu",
    # All parts of a page share one process. There is no login in this Chrome that one website could steal from another.
    "--disable-site-isolation-trials",
]
SECONDS = 45  # the longest wait for a page to answer
WAITING_ROOM = 30  # seconds to wait when a site puts a check before its page
LONGEST = 240  # seconds for everything that is done with one page
CHROMES = (
    {"channel": "chrome", "chromium_sandbox": True},  # the Chrome that is on the computer
    {"chromium_sandbox": True},  # the one from `python -m playwright install chromium`
    {"channel": "chrome", "chromium_sandbox": False},  # some servers can't use Chrome's sandbox
)
NOT_THERE = re.compile(r"is not found at|Executable doesn't exist")
CRASHED = re.compile(r"crashed|has been closed")
NO_CHROME = "this page needs Google Chrome, and it is not on this computer"
NOT_STARTED = "this page needs Google Chrome, and it did not start"

# What a list of ways to sort says, and its choice for the newest jobs first
SORT_BY = re.compile(r"\bsort|\border by\b", re.I)
NEWEST = re.compile(
    r"^(?:sort(?:ed)? by:? )?(?:newest(?: first| to oldest)?|most recent|latest|date posted|posted date|posting date"
    r"|(?:post(?:ed|ing) )?date \(?(?:newest|new to old|desc).*)$",
    re.I,
)
# Makes that choice in the usual form fields.
SORT = """newest => {
  const words = new RegExp(newest, "i");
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

# Shows as many jobs at once as the page can, where people can choose between 10, 25 and 50.
SHOW_MOST = """() => {
  for (const list of document.querySelectorAll("select")) {
    const sizes = [...list.options].map(option => /^(?:show )?\\d+(?: per page| results| jobs)?$/i.test(option.text.trim()) ? parseInt(option.text.match(/\\d+/)) : 0);
    const about = [list.name, list.id, list.getAttribute("aria-label"), list.labels?.[0]?.innerText].join(" ");
    const most = Math.max(...sizes);
    if (sizes.length < 2 || Math.min(...sizes) < 5 || most > 500 || /radius|distance|mile|year|month|day/i.test(about)) continue;
    if (sizes[list.selectedIndex] === most) return false;
    list.selectedIndex = sizes.indexOf(most);
    list.dispatchEvent(new Event("input", { bubbles: true }));
    list.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }
  return false;
}"""

# Presses the button for more jobs. `skip` is how many such buttons brought nothing before.
PRESS = """skip => {
  const words = /^(?:(?:load|show|view|see) more(?: (?:jobs|results|openings|positions|roles|opportunities))?|more (?:jobs|results|openings|positions|listings)|(?:go to |view )?(?:the )?next(?: (?:page|results)\\b.*)?)\\W*$/i;
  const visible = item => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== "hidden";
  const off = item => item.disabled || item.getAttribute("aria-disabled") === "true" || /\\bdisabled\\b/.test(item.className + " " + (item.parentElement?.className ?? ""));
  const names = item => [item.innerText, item.getAttribute("aria-label"), item.title, item.value];
  const button = "button, a, [role=button], input[type=button]";
  const works = item => item.matches(button) || (!item.children.length && !item.closest(button) && getComputedStyle(item).cursor === "pointer");
  const found = [...document.querySelectorAll(button + ", span, div, li, p, label")]
    .filter(item => names(item).some(name => words.test((name ?? "").toString().trim())) && visible(item) && !off(item) && works(item));
  found.reverse();
  found[skip]?.click();
  return found.length > skip;
}"""

# Presses the number of a page, where the pages are only a row of numbers.
TURN_TO = """page => {
  const says = item => (item.innerText ?? "").trim();
  const numbers = row => [...row.querySelectorAll("*")].filter(item => !item.children.length && /^\\d+$/.test(says(item))).map(item => Number(says(item)));
  const found = [...document.querySelectorAll("a, button, li, span, div")].find(item => {
    if (item.children.length || says(item) !== String(page) || !item.getClientRects().length) return false;
    const row = item.closest("ul, ol, nav") ?? item.parentElement?.parentElement;
    const others = row ? numbers(row) : [];
    return others.length <= 15 && others.includes(page - 1) && others.includes(1);
  });
  found?.click();
  return Boolean(found);
}"""

# Sends the cookies of the other server along, or not when that server doesn't want them.
ASK = """async ([address, headers]) => {
  const ask = (credentials) => fetch(address, { headers, credentials }).then((answer) => answer.json());
  return ask("include").catch(() => ask("same-origin"));
}"""
# Scrolls to the end and says how long the page is now.
GROW = "() => { scrollTo(0, document.documentElement.scrollHeight); return document.body?.innerText.length ?? 0 }"


class Chrome:
    def __init__(self) -> None:
        self._playwright = None
        self._browser: Browser | None = None
        self._changing = asyncio.Lock()  # while it starts or closes
        self._tabs = asyncio.Semaphore(TABS)
        self._alone = asyncio.Lock()
        self._wanted = 0  # pages that are open or wait for their turn

    async def close(self) -> None:
        """Take it out of the memory, unless somebody is waiting for a page. It starts again when it is needed."""
        async with self._changing:
            if self._wanted:
                return
            with suppress(Error):
                if self._browser:
                    await self._browser.close()
            if self._playwright:
                await self._playwright.stop()
            self._browser = self._playwright = None

    async def _start(self) -> Browser:
        async with self._changing:
            if self._browser and self._browser.is_connected():
                return self._browser
            self._playwright = self._playwright or await async_playwright().start()
            problem = ""
            for options in CHROMES:
                if not options["chromium_sandbox"] and not (os.environ.get("CI") or os.geteuid() == 0):
                    continue
                try:
                    self._browser = await self._playwright.chromium.launch(args=SMALLER, **options)
                    return self._browser
                except Error as error:
                    if not NOT_THERE.search(error.message):
                        problem = problem or error.message
            if problem:
                print(problem, file=sys.stderr)
            raise SourceError(NOT_STARTED if problem else NO_CHROME)

    @asynccontextmanager
    async def open(self, address: str, answers: list | None = None) -> AsyncIterator[Tab]:
        """Use it as `async with chrome.open(address) as tab:`. Everything the page loads is added to `answers`."""
        self._wanted += 1
        try:
            async with self._tabs:
                browser = await self._start()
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
        except Error as error:
            if CRASHED.search(error.message):
                raise TooHeavy("the page took too much memory in Chrome") from None
            reason = re.search(r"net::(ERR_\w+)", str(error))  # which of the two hung up, and why
            raise SourceError("Chrome could not open the page" + (f" ({reason[1]})" if reason else "")) from None
        finally:
            self._wanted -= 1
            await self.close()

    @asynccontextmanager
    async def alone(self) -> AsyncIterator[None]:
        """Only one page at a time for a while, because a heavy page can need all the memory."""
        async with self._alone, self._tabs:
            yield


@contextmanager
def _can_be_gone() -> Iterator[None]:
    """One part of a page can go away at any time. It is only a problem when the server has stopped the whole page."""
    try:
        yield
    except Error as error:
        if CRASHED.search(error.message):
            raise


class Tab:
    def __init__(self, page: Page):
        self._page = page
        self._number = 1  # of the page of the list that is shown
        self._asked: dict = {}  # what the scripts of the page are still waiting for, and since when
        page.set_default_timeout(SECONDS * 1000)
        page.on("request", self._note)
        page.on("requestfinished", lambda request: self._asked.pop(request, None))
        page.on("requestfailed", lambda request: self._asked.pop(request, None))

    def _note(self, request) -> None:
        if request.resource_type in ("xhr", "fetch"):
            self._asked[request] = time.monotonic()

    def _is_loading(self) -> bool:
        """Something that takes very long is probably not the list, but a chat window that waits for a message."""
        return any(time.monotonic() - since < 6 for since in self._asked.values())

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
            with _can_be_gone():
                if frame.url.startswith("http"):
                    found.append((frame.url, await frame.content()))
        return found

    async def _try(self, script: str, value: int | str | None = None) -> bool:
        """Run a script in the page and in the pages inside it, until it has done something in one of them."""
        for frame in self._page.frames:
            with _can_be_gone():
                if await frame.evaluate(script, value):
                    await self._settle()
                    return True
        return False

    async def ask(self, address: str, headers: dict[str, str]) -> Any:
        """Ask for data from inside the page, the way its own scripts do."""
        try:
            return await self._page.evaluate(ASK, [address, headers])
        except Error:
            raise SourceError("the page got no answer from its server") from None

    async def sort_by_date(self) -> bool:
        """Ask for the newest jobs first, on sites that let people choose."""
        return await self._try(SORT, NEWEST.pattern) or await self._sort_in_a_menu()

    async def _sort_in_a_menu(self) -> bool:
        """Many sites draw a list of choices themselves, and it is only there after a click."""
        for frame in self._page.frames:
            button = frame.get_by_role("button", name=SORT_BY).and_(frame.locator("[aria-haspopup]"))
            menu = frame.get_by_role("combobox", name=SORT_BY).or_(button).first
            choices = [frame.get_by_role(role, name=NEWEST) for role in ("option", "menuitem", "menuitemradio")]
            with _can_be_gone():
                if await menu.is_visible() and await menu.evaluate("menu => menu.tagName") != "SELECT":
                    try:
                        await _press(menu)
                        await _press(choices[0].or_(choices[1]).or_(choices[2]).first)
                    except TooSlow:  # it has no such choice
                        await self._page.keyboard.press("Escape")
                        continue
                    await self._settle()
                    return True
        return False

    async def show_most(self) -> bool:
        return await self._try(SHOW_MOST)

    async def press_more(self, skip: int = 0) -> bool:
        """Press "Next" or "Load more", or else the number of the next page. False when there is nothing to press."""
        await self._page.request_gc()  # by itself, Chrome keeps what the last pages left behind for a long time
        if await self._try(PRESS, skip):
            return True
        if await self._try(TURN_TO, self._number + 1):
            self._number += 1
            return True
        return False

    async def _settle(self) -> None:
        """Wait until the page has what it asked for and stops growing. Some load more when they are scrolled down."""
        with suppress(TooSlow):  # this only waits after the first look at a page, not after a button
            await self._page.wait_for_load_state("networkidle", timeout=12_000)
        size, now, until = -1, 0, time.monotonic() + 12
        while time.monotonic() < until:
            with suppress(Error):
                now = await self._page.evaluate(GROW)
            if now == size and not self._is_loading():
                return
            size = now
            await self._page.wait_for_timeout(700)


async def _press(item: Locator) -> None:
    """Click it like a person, or directly when something is in front of it, such as a question about cookies."""
    try:
        await item.click(timeout=3000)
    except TooSlow:
        await item.dispatch_event("click", timeout=1000)


async def _try_it(address: str) -> None:
    chrome = Chrome()
    try:
        async with chrome.open(address):
            print("Chrome works.")
    finally:
        await chrome.close()


if __name__ == "__main__":  # deploy/install.sh uses this
    try:
        asyncio.run(_try_it(*sys.argv[1:] or ["https://example.com"]))
    except SourceError as problem:
        sys.exit(str(problem))
