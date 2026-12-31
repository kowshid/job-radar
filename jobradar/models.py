"""The small data types that the rest of the program passes around."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


class SourceError(Exception):
    """A site could not be read.

    The message is written for people, because it goes in the email.
    `missing` is True when the page does not exist, so the link is probably wrong.
    """

    def __init__(self, message: str, missing: bool = False):
        super().__init__(message)
        self.missing = missing


class NoConnection(SourceError):
    """The site did not answer at all. That is not a refusal, so a browser may still get through."""


class TooHeavy(SourceError):
    """Chrome needed more memory for a page than it may have. Alone, the page may still work."""


def bad_answer(status: int) -> SourceError:
    """What an HTTP status means, in plain words."""
    if status in (401, 403):
        return SourceError(f"the site refused the request ({status})")
    if status in (404, 410):
        return SourceError(f"the page was not found ({status})", missing=True)
    if status == 429:
        return SourceError("the site asked for fewer requests (429)")
    if status >= 500:
        return SourceError(f"the site has a problem of its own ({status})")
    return SourceError(f"the site answered with an error ({status})")


@dataclass(slots=True)
class Job:
    id: str  # unique within one link
    title: str
    url: str
    place: str = ""
    posted: date | None = None  # the UTC day it went live, if the site says so


class Newest(list[Job]):
    """The newest jobs of a site that has more of them. `total` is how many the site has."""

    def __init__(self, jobs: list[Job], total: int):
        super().__init__(jobs)
        self.total = total
