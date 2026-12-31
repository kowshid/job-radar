"""Safe ways to change files that the website and the nightly run share."""

from __future__ import annotations

import fcntl
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def alone(folder: Path, task: str = "files", notice: str = "") -> Iterator[None]:
    """Only one program at a time does this task in this folder. The others wait here, and print the notice."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f".{task}.lock").open("w") as lock:
        if notice:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(notice, flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def write(path: Path, content: str | bytes, private: bool = False) -> None:
    """Replace a file in one step, so that nobody ever reads half of it. A private file is only for its owner."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700 if private else 0o755)
    handle, unfinished = tempfile.mkstemp(dir=path.parent, prefix=".")
    with os.fdopen(handle, "wb") as file:
        file.write(content if isinstance(content, bytes) else content.encode("utf-8"))
    os.chmod(unfinished, 0o600 if private else 0o644)
    os.replace(unfinished, path)


def lines(path: Path) -> list[str]:
    """The lines of a text file. Empty ones and those with a # in front don't count."""
    if not path.exists():
        return []
    found = (line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines())
    return [line for line in found if line and not line.startswith("#")]
