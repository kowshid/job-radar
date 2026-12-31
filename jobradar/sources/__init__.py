"""One reader for each hiring system, and two for ordinary web pages.

To support another system, add a module here and put its name in the list below. It needs:

    NAME                          what people call it
    read(board, web)              every open job on a board, as a list of Job. A site that can sort by
                                  date may return only its newest jobs, as Newest

and what it has of these:

    find(text)                    the boards that a link or a page's HTML points to
    find_in_page(address, page)   the board, for systems that run on the company's own address. It may
                                  guess, because a board only counts when it can be read
    company(board, web)           the company's name, or "" if the system doesn't say
    settle(board, web)            the full name of a board, when links can leave out a part of it
    details(job, board, web)      fill in a job's place and day, if the list left them out
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from importlib import import_module
from types import ModuleType

_NAMES = """
    workday greenhouse lever ashby smartrecruiters oracle adp myjobs ukg paycor paylocity paycom dayforce isolved zoho
    phenom radancy successfactors eightfold brassring sense page chrome
""".split()


class _Sources(Mapping[str, ModuleType]):
    """The readers by their names. A reader is loaded when it is first used, because the website only needs the names."""

    def __getitem__(self, name: str) -> ModuleType:
        if name not in _NAMES:
            raise KeyError(name)
        return import_module(f"{__name__}.{name}")

    def __contains__(self, name: object) -> bool:
        return name in _NAMES

    def __iter__(self) -> Iterator[str]:
        return iter(_NAMES)

    def __len__(self) -> int:
        return len(_NAMES)


SOURCES = _Sources()

# A link that could not be read when it was added. It stays on the list and shows in the email.
UNKNOWN = "unknown"


def can(system: str, what: str) -> bool:
    """Whether a reader has one of the optional functions above."""
    return hasattr(SOURCES.get(system), what)
