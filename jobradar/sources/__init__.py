"""One reader for each hiring system, and two for ordinary web pages.

To support another system, add a module here and put it in SOURCES below. It needs:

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

from . import (
    adp,
    ashby,
    brassring,
    chrome,
    dayforce,
    eightfold,
    greenhouse,
    isolved,
    lever,
    myjobs,
    oracle,
    page,
    paycom,
    paycor,
    paylocity,
    phenom,
    radancy,
    sense,
    smartrecruiters,
    successfactors,
    ukg,
    workday,
    zoho,
)

SOURCES = {
    "workday": workday,
    "greenhouse": greenhouse,
    "lever": lever,
    "ashby": ashby,
    "smartrecruiters": smartrecruiters,
    "oracle": oracle,
    "adp": adp,
    "myjobs": myjobs,
    "ukg": ukg,
    "paycor": paycor,
    "paylocity": paylocity,
    "paycom": paycom,
    "dayforce": dayforce,
    "isolved": isolved,
    "zoho": zoho,
    "phenom": phenom,
    "radancy": radancy,
    "successfactors": successfactors,
    "eightfold": eightfold,
    "brassring": brassring,
    "sense": sense,
    "page": page,
    "chrome": chrome,
}

# A link that could not be read when it was added. It stays on the list and shows in the email.
UNKNOWN = "unknown"


def can(system: str, what: str) -> bool:
    """Whether a reader has one of the optional functions above."""
    return hasattr(SOURCES.get(system), what)
