"""Who can log in. The file has one person on each line: the email address and a scrambled password.

People are added on the server, with ./radar user. The website has no way to sign up.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

from . import files
from .mailer import is_address

SHORTEST = 10


class PeopleError(Exception):
    """The message is written for people."""


def load(path: Path) -> dict[str, str]:
    return dict(line.split(" ", 1) for line in files.lines(path))


def add(path: Path, email: str, password: str) -> None:
    """Let somebody log in, or give them a new password."""
    email = email.strip().lower()
    if not is_address(email):
        raise PeopleError(f"{email} is not an email address.")
    if len(password) < SHORTEST:
        raise PeopleError(f"The password needs at least {SHORTEST} characters.")
    _save(path, load(path) | {email: generate_password_hash(password)})


def remove(path: Path, email: str) -> None:
    people = load(path)
    if email.strip().lower() not in people:
        raise PeopleError(f"{email} has no login. These people do: {', '.join(people) or 'nobody'}.")
    del people[email.strip().lower()]
    _save(path, people)


def is_right(path: Path, email: str, password: str) -> bool:
    """This takes just as long for people without a login, so nobody can find out who has one."""
    scrambled = load(path).get(email.strip().lower())
    return check_password_hash(scrambled or _nobody(), password) and scrambled is not None


def _save(path: Path, people: dict[str, str]) -> None:
    files.write(path, "".join(f"{email} {scrambled}\n" for email, scrambled in people.items()), private=True)


@cache
def _nobody() -> str:
    return generate_password_hash("nobody")
