"""The lists of companies: one file for each, and the file's name is the name of the list.

    lists/michigan.txt    one company on each line, with or without a name in front of the link:
                          Corewell Health https://spectrumhealth.wd5.myworkdayjobs.com/CorewellHealthCareers/
    lists/dc.csv          one company in each row, with the link in any of its cells
    lists/ohio.xlsx       the same, on the first sheet

The files belong to the people who use the program. It only changes one when somebody adds or
removes a company on the website or in the terminal.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from zipfile import BadZipFile

from . import files
from .links import Request, key, parse
from .sources import SOURCES

KINDS = (".txt", ".csv", ".xlsx")


class ListError(Exception):
    """The message is written for people."""


def names(folder: Path) -> list[str]:
    found = {path.stem for path in folder.glob("*") if path.suffix.lower() in KINDS and path.stem[:1] not in ".~"}
    return sorted(found, key=str.casefold)


def title(name: str) -> str:
    """michigan becomes Michigan, dc becomes DC, and names with capitals stay as they are."""
    words = re.sub(r"[-_]+", " ", name)
    if not words.islower():
        return words
    return words.upper() if len(words) <= 3 else words.title()


def read(folder: Path, name: str) -> list[Request]:
    """The companies of a list, each one once."""
    return _once([request for path in files_of(folder, name) for request in from_file(path.name, path.read_bytes())])


def from_file(name: str, content: bytes) -> list[Request]:
    """Read the links in a file of one of the three kinds."""
    kind = Path(name).suffix.lower()
    if kind not in KINDS:
        raise ListError(f"{name} is not a .txt, .csv or .xlsx file.")
    return [request for row in _rows(kind, content) for request in _requests(row)]


def create(folder: Path, name: str) -> str:
    """Start an empty list. Returns its name."""
    name = " ".join(name.split())
    if not re.fullmatch(r"\w[\w &-]{0,39}", name):
        raise ListError("A name can have up to 40 letters, digits and spaces.")
    if same := [other for other in names(folder) if title(other).casefold() == title(name).casefold()]:
        raise ListError(f"There is already a list called {title(same[0])}.")
    files.write(folder / f"{name}.txt", "")
    return name


def add(folder: Path, name: str, requests: list[Request]) -> list[Request]:
    """Write companies at the end of a list. Returns the ones that were not on it yet."""
    known = {key(request.url) for request in read(folder, name)}
    new = _once([request for request in requests if key(request.url) not in known])
    paths = files_of(folder, name)
    path = paths[0] if paths else folder / f"{name}.txt"
    if new:
        _change(path, path.read_bytes() if paths else b"", new=new)
    return new


def remove(folder: Path, name: str, url: str) -> None:
    for path in files_of(folder, name):
        _change(path, path.read_bytes(), without=key(url))


def delete(folder: Path, name: str, to: Path) -> None:
    """Move the file away, in case somebody wants it back."""
    to.mkdir(parents=True, exist_ok=True)
    for path in files_of(folder, name):
        path.replace(to / path.name)


def _once(requests: list[Request]) -> list[Request]:
    unique: dict[str, Request] = {}
    for request in requests:
        unique.setdefault(key(request.url), request)
    return list(unique.values())


def files_of(folder: Path, name: str) -> list[Path]:
    return sorted(path for path in folder.glob("*") if path.stem == name and path.suffix.lower() in KINDS)


# The three kinds of files. A row is a list of cells, and a line of a text file is a row with one cell.


def _rows(kind: str, content: bytes) -> list[dict[str, str] | str]:
    """Each row as one text, or by the names of its columns if the first row has a column called url."""
    if kind == ".txt":
        return _text(content).splitlines()
    if kind == ".csv":
        rows = list(csv.reader(io.StringIO(_text(content), newline=""), _dialect(_text(content))))
    else:
        rows = [[_cell(cell) for cell in row] for row in _sheet(content).iter_rows()]
    head = _head(rows)
    if "url" in head:
        return [dict(zip(head, row, strict=False)) for row in rows]
    return [" ".join(row) for row in rows]


def _requests(row: dict[str, str] | str) -> list[Request]:
    if isinstance(row, str):
        return parse(row)
    requests = parse(row["url"] if "url" in row else "")
    for request in requests[:1]:
        request.company = " ".join(row.get("company", "").split()) or request.company
        if (system := row.get("system", "").strip().lower()) in SOURCES:
            request.system, request.board = system, row.get("board", "").strip()
    return requests


def _change(path: Path, content: bytes, new: list[Request] = (), without: str = "") -> None:
    """Write a file again, with more companies or without one."""

    def has(row: dict[str, str] | str) -> bool:
        return bool(without) and without in [key(request.url) for request in _requests(row)]

    kind = path.suffix.lower()
    rows = _rows(kind, content) if content else []
    if kind == ".txt":
        kept = [row for row in rows if not has(row)]
        files.write(path, "".join(f"{line}\n" for line in [*kept, *map(_line, new)]))
    elif kind == ".csv":
        dialect, text = _dialect(_text(content)), io.StringIO(newline="")
        cells = list(csv.reader(io.StringIO(_text(content), newline=""), dialect))
        writer = csv.writer(text, delimiter=dialect.delimiter, lineterminator="\n")
        writer.writerows(row for row, whole in zip(cells, rows, strict=True) if not has(whole))
        writer.writerows(_as_row(request, _head(cells)) for request in new)
        files.write(path, text.getvalue())
    else:
        sheet = _sheet(content)
        head = _head([[_cell(cell) for cell in row] for row in sheet.iter_rows(max_row=1)])
        for number in [number for number, row in enumerate(rows, 1) if has(row)][::-1]:
            sheet.delete_rows(number)
        for request in new:
            sheet.append(_as_row(request, head))
        saved = io.BytesIO()
        sheet.parent.save(saved)
        files.write(path, saved.getvalue())


def _line(request: Request) -> str:
    how = f"{request.system}:{request.board}" if request.board else request.system
    return " ".join(part for part in (request.company, request.url, how) if part)


def _as_row(request: Request, head: list[str]) -> list[str]:
    if "url" not in head:
        return [request.company, request.url]
    return [getattr(request, column, "") for column in head]


def _head(rows: list[list[str]]) -> list[str]:
    return [cell.strip().lower() for cell in rows[0]] if rows else []


def _text(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:  # an older Excel on Windows
        return content.decode("cp1252", "replace")


def _dialect(text: str) -> type[csv.Dialect]:
    """Excel uses semicolons in some countries."""
    first = text.split("\n", 1)[0]

    class Found(csv.excel):
        delimiter = max(",;\t", key=first.count)

    return Found


def _sheet(content: bytes):
    from openpyxl import load_workbook  # only here, because it is slow to load

    try:
        return load_workbook(io.BytesIO(content)).worksheets[0]
    except (BadZipFile, KeyError, OSError, ValueError):
        raise ListError("This Excel file can't be opened. Save it as .xlsx and try again.") from None


def _cell(cell) -> str:
    """What the cell says, and the link behind it."""
    words = "" if cell.value is None else str(cell.value)
    link = cell.hyperlink.target if cell.hyperlink else ""
    return f"{words} {link}" if link and link not in words else words
