"""The list of companies to watch, kept in links.csv."""

from __future__ import annotations

import csv
import re
from dataclasses import astuple, dataclass, fields
from pathlib import Path

from .sources import SOURCES, UNKNOWN
from .text import slug


@dataclass
class Link:
    company: str
    url: str
    system: str
    board: str
    added: str

    @property
    def where(self) -> str:
        """What the reader opens: the board, or the address itself for an ordinary web page."""
        return self.board or self.url

    @property
    def id(self) -> str:
        """Names the file that holds this link's saved jobs."""
        return slug(f"{self.system}-{self.where}")


COLUMNS = [column.name for column in fields(Link)]


def load(path: Path) -> list[Link]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as file:
        rows = [{key: (row.get(key) or "").strip() for key in COLUMNS} for row in csv.DictReader(file)]
    links = []
    for row in rows:
        if row["url"]:
            row["system"] = row["system"].lower() if row["system"].lower() in SOURCES else UNKNOWN
            row["company"] = row["company"] or row["board"] or row["url"]
            links.append(Link(**row))
    return list({link.id: link for link in links}.values())


def save(path: Path, links: list[Link]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(astuple(link) for link in links)


def remove(links: list[Link], wanted: str) -> str:
    """Take one company off the list. `wanted` is its name or its link. Says what happened."""

    def plain(text: str) -> str:
        return text.strip().lower().rstrip("/")

    wanted = _BULLET.sub("", wanted)
    names = {plain(wanted), *(plain(request.url) for request in parse(wanted))}
    found = [link for link in links if names & {plain(link.company), plain(link.url)}]
    if len(found) == 1:
        links.remove(found[0])
        return f"Removed {found[0].company}. Its saved jobs are deleted in the next nightly run."
    if found:
        return f"Not removed: {len(found)} companies have this name. Use the link instead."
    similar = [link.company for link in links if plain(wanted) in plain(link.company)]
    hint = f" Do you mean {' or '.join(similar)}?" if 0 < len(similar) <= 5 else ""
    return f"Not removed: no company on the list has this name or link.{hint}"


@dataclass
class Request:
    """One line that somebody typed: a link, and maybe a name and a board."""

    url: str
    company: str = ""
    system: str = ""
    board: str = ""


_REST = r"(?:[^\s<>\"'()\[\]]|\([^\s()]*\)|\[[^\s\[\]]*\])"  # brackets only in pairs, as in filter[category]=IT
_URL = re.compile(rf"https?://{_REST}+", re.I)
_BARE_URL = re.compile(rf"(?<![\w@.])(?:[\w-]+\.)+[a-z]{{2,}}(?:/{_REST}*)?", re.I)
_BULLET = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+")  # in front of a line that was copied from a list
_WITH_BOARDS = [system for system in SOURCES if system not in ("page", "chrome")]
_BOARD = re.compile(rf"(?<!\S)({'|'.join(_WITH_BOARDS)}):((?!//)\S+)", re.I)


def parse(text: str) -> list[Request]:
    """Read links that were typed or pasted, one or more to a line.

    All of these work:
        https://www.sentinelone.com/jobs
        Corewell Health https://spectrumhealth.wd5.myworkdayjobs.com/CorewellHealthCareers/
        SentinelOne, www.sentinelone.com/jobs greenhouse:sentinellabs
    """
    requests = []
    for line in text.splitlines():
        board = _BOARD.search(line)
        if board:
            line = line[: board.start()] + line[board.end() :]
        found = list(_URL.finditer(line)) or list(_BARE_URL.finditer(line))
        for number, match in enumerate(found):
            name = line[: match.start()] if number == 0 else ""
            name = _BULLET.sub("", name).strip(" \t,;:|-()[]<\"'")
            url = match[0].rstrip(".,;:!")
            requests.append(
                Request(
                    url=url if url.lower().startswith("http") else "https://" + url,
                    company=" ".join(name.split()),
                    system=board[1].lower() if board and len(found) == 1 else "",
                    board=board[2] if board and len(found) == 1 else "",
                )
            )
    return requests
