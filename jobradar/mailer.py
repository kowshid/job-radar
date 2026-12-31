"""Sends the email through a Gmail account, with an app password.

Each subscriber gets a separate email, so nobody sees the other addresses.
"""

from __future__ import annotations

import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from . import files, render

MOST_SUBSCRIBERS = 5


class MailError(Exception):
    pass


def is_address(text: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", text))


def checked(addresses: list[str]) -> list[str]:
    """Subscribers from the file or from the website."""
    addresses = list(dict.fromkeys(address.strip().lower() for address in addresses if address.strip()))
    if wrong := [address for address in addresses if not is_address(address)]:
        raise MailError(f"{wrong[0]} is not an email address.")
    if len(addresses) > MOST_SUBSCRIBERS:
        raise MailError(f"There are {len(addresses)} subscribers. There can be {MOST_SUBSCRIBERS}.")
    return addresses


def subscribers(path: Path) -> list[str]:
    addresses = checked(files.lines(path))
    if not addresses:
        raise MailError("There are no subscribers yet. Add an email address on the website, under Settings.")
    return addresses


class Mailbox:
    """Use it as `with Mailbox.from_file(path) as mailbox:`."""

    def __init__(self, address: str, password: str, host: str = "smtp.gmail.com", port: int = 587):
        self.address, self.host, self.port = address, host, port
        self._password = password
        self._server: smtplib.SMTP | None = None

    @classmethod
    def from_file(cls, path: Path) -> Mailbox:
        """The file has the Gmail address on the first line and the app password on the second."""
        account = files.lines(path)
        if len(account) != 2:
            raise MailError("There is no Gmail account to send with yet. Run: ./radar gmail")
        # Google shows app passwords in four groups. The spaces are not part of it.
        return cls(account[0], "".join(account[1].split()))

    def __enter__(self) -> Mailbox:
        try:
            self._server = smtplib.SMTP(self.host, self.port, timeout=60)
            self._server.starttls(context=ssl.create_default_context())
            self._server.login(self.address, self._password)
        except smtplib.SMTPAuthenticationError:
            raise MailError(
                "Gmail did not accept the address and app password. Make a new app password at "
                "https://myaccount.google.com/apppasswords and run ./radar gmail again."
            ) from None
        except (OSError, smtplib.SMTPException) as error:
            raise MailError(f"Could not connect to Gmail: {error}") from None
        return self

    def __exit__(self, *_: object) -> None:
        if self._server:
            try:
                self._server.quit()
            except smtplib.SMTPException:
                pass

    def send(self, message: EmailMessage) -> None:
        assert self._server
        try:
            self._server.send_message(message)
        except (OSError, smtplib.SMTPException) as error:
            raise MailError(f"Gmail did not send it: {error}") from None

    def report_message(self, report: dict, to: str) -> EmailMessage:
        message = self._new(to, render.subject(report))
        message.set_content(render.text(report))
        message.add_alternative(render.html(report), subtype="html")
        attached = render.attachment(report)
        if attached:
            name, content = attached
            message.add_attachment(content.encode("utf-8-sig"), maintype="text", subtype="csv", filename=name)
        return message

    def test_message(self, to: str) -> EmailMessage:
        message = self._new(to, "Job Radar can send you email")
        message.set_content("This is a test. If you can read it, the email part of Job Radar works.\n")
        return message

    def _new(self, to: str, subject: str) -> EmailMessage:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = formataddr(("Job Radar", self.address))
        message["To"] = to
        message["Date"] = formatdate()
        message["Message-ID"] = make_msgid(domain=self.address.split("@")[-1])
        return message
