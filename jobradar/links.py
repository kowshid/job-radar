"""Links to career pages: how to read what somebody typed, and what the program found out about each one."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import astuple, dataclass, fields
from pathlib import Path

from . import files
from .sources import SOURCES, UNKNOWN
from .text import slug


@dataclass
class Link:
    url: str
    company: str = ""  # "" when nobody typed a name and the site was not read yet
    system: str = UNKNOWN
    board: str = ""

    @property
    def name(self) -> str:
        return self.company or name_from_address(self.url, self.board)

    @property
    def where(self) -> str:
        """What the reader opens: the board, or the address itself for an ordinary web page."""
        return self.board or self.url

    @property
    def id(self) -> str:
        """Names the file that holds this link's saved jobs."""
        return slug(f"{self.system}-{self.where}")


COLUMNS = [column.name for column in fields(Link)]


def key(url: str) -> str:
    """The same for every way to write one address."""
    return re.sub(r"^https?://(?:www\.)?", "", url.strip(), flags=re.I).rstrip("/").lower()


def load(path: Path) -> dict[str, Link]:
    """What is known about each link, by its key."""
    if not path.exists():
        return {}
    known = {}
    for row in csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))):
        link = Link(**{column: (row.get(column) or "").strip() for column in COLUMNS})
        link.system = link.system if link.system in SOURCES else UNKNOWN
        known[key(link.url)] = link
    return known


def save(path: Path, links: list[Link]) -> None:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(astuple(link) for link in links)
    files.write(path, text.getvalue())


@dataclass
class Request:
    """What somebody typed: a link, and maybe a name and how to read it."""

    url: str
    company: str = ""
    system: str = ""
    board: str = ""


_REST = r"(?:[^\s<>\"'()\[\]]|\([^\s()]*\)|\[[^\s\[\]]*\])"  # brackets only in pairs, as in filter[category]=IT
_URL = re.compile(rf"https?://{_REST}+", re.I)
_BARE_URL = re.compile(rf"(?<![\w@.])(?:[\w-]+\.)+[a-z]{{2,}}(?:/{_REST}*)?", re.I)
_BULLET = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+")  # in front of a line that was copied from a list
_WITH_BOARDS = [system for system in SOURCES if system not in ("page", "chrome")]
_BOARD = re.compile(rf"(?<!\S)(?:({'|'.join(_WITH_BOARDS)}):((?!//)\S+)|(?<=\S\s)(page|chrome)()\s*$)", re.I)


def parse(text: str) -> list[Request]:
    """Read links that were typed or pasted, one or more to a line.

    All of these work:
        https://www.sentinelone.com/jobs
        Corewell Health https://spectrumhealth.wd5.myworkdayjobs.com/CorewellHealthCareers/
        SentinelOne, www.sentinelone.com/jobs greenhouse:sentinellabs
        BEUMER Group https://www.beumergroup.com/careers/jobs/ chrome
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
                    system=(board[1] or board[3]).lower() if board and len(found) == 1 else "",
                    board=board[2] or "" if board and len(found) == 1 else "",
                )
            )
    return requests


_NOT_THE_NAME = set("www career careers job jobs apply talent talents recruiting work co com org net".split())


def name_from_address(url: str, board: str = "") -> str:
    """A last resort: "https://careers.acme-labs.com/jobs" becomes "Acme Labs"."""
    name = board.split("/")[1 if "ultipro" in board and "/" in board else 0].removeprefix("eu:")
    if re.search(r"\d.*\d.*\d", name):  # a code, not a name
        name = f"{url.split('//')[-1].split('/')[0]} {name[:8]}"
    elif not name or "." in name:
        parts = url.split("//")[-1].split("/")[0].split(".")
        named = [part for part in parts[:-1] if part not in _NOT_THE_NAME] or parts[-1:]
        name = named[0 if "myworkday" in url else -1]
    return name if " " in name else name.replace("-", " ").replace("_", " ").title()
