"""Saves pages the way the program sees them, to find out why one is read wrong."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from playwright.async_api import Error

from .models import SourceError
from .web import Web

LONGEST_ANSWER = 50_000  # characters to keep of each list that a page loads


async def save(addresses: list[str], web: Web, path: Path) -> None:
    pages = await asyncio.gather(*(_look_at(address, web) for address in addresses))
    with ZipFile(path, "w", ZIP_DEFLATED) as file:
        for number, (address, files) in enumerate(zip(addresses, pages, strict=True), 1):
            for name, text in files.items():
                file.writestr(f"{number:02}-{urlsplit(address).netloc}/{name}", text)


async def _look_at(address: str, web: Web) -> dict[str, str]:
    """The page as a file, the same page in Chrome before and after "Load more", and the data it loaded."""
    files, notes = {}, [address]
    try:
        here, files["page.html"] = await web.get_page(address)
        notes.append(f"page.html: {here}")
    except SourceError as error:
        notes.append(f"no page.html: {error}")
    answers: list = []
    try:
        async with web.chrome.open(address, answers) as tab:
            for step in ("chrome", "more"):
                if step == "more" and not await tab.press_more():
                    break
                for number, (here, html) in enumerate(await tab.frames(), 1):
                    files[f"{step}-{number}.html"] = html
                    notes.append(f"{step}-{number}.html: {here}")
            files["data.json"] = json.dumps([data for answer in answers if (data := await _data(answer))], indent=1)
    except SourceError as error:
        notes.append(f"Chrome stopped: {error}")
    return {"notes.txt": "\n".join(notes), **files}


async def _data(answer) -> dict | None:
    if "json" not in answer.headers.get("content-type", ""):
        return None
    try:
        async with asyncio.timeout(10):
            text = (await answer.body()).decode(errors="replace")
    except (Error, TimeoutError):  # Chrome didn't keep it, or it has no end
        return None
    question = answer.request
    return {
        "question": f"{question.method} {question.url}",
        "headers": question.headers,  # Chrome leaves the cookies out here
        "body": (question.post_data_buffer or b"").decode(errors="replace"),
        "answer": text[:LONGEST_ANSWER],
    }
