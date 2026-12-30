"""Sends the email through a Gmail account, with an app password.

Each subscriber gets a separate email, so nobody sees the other addresses.

The repo is public, and so is the log of every run on GitHub. That is why the addresses come from
GitHub secrets, and why no message in here has an address in it.
"""

from __future__ import annotations

import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from . import render

MOST_SUBSCRIBERS = 5


class MailError(Exception):
    pass


def subscribers() -> list[str]:
    """The addresses in SUBSCRIBERS, with commas or spaces between them."""
    addresses = list(dict.fromkeys(re.split(r"[\s,;]+", os.environ.get("SUBSCRIBERS", "").strip(" \t\r\n,;"))))
    if addresses == [""]:
        raise MailError("The secret SUBSCRIBERS is not set. SETUP.md explains how, in step 4.")
    for number, address in enumerate(addresses, 1):
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
            raise MailError(f"Number {number} in SUBSCRIBERS is not an email address.")
    if len(addresses) > MOST_SUBSCRIBERS:
        raise MailError(f"SUBSCRIBERS has {len(addresses)} addresses. It can have {MOST_SUBSCRIBERS}.")
    return addresses


class Mailbox:
    """Use it as `with Mailbox.from_environment() as mailbox:`."""

    def __init__(self, address: str, password: str, host: str = "smtp.gmail.com", port: int = 587):
        self.address, self.host, self.port = address, host, port
        self._password = password
        self._server: smtplib.SMTP | None = None

    @classmethod
    def from_environment(cls) -> Mailbox:
        address = os.environ.get("GMAIL_ADDRESS", "").strip()
        # Google shows app passwords in four groups. The spaces are not part of it.
        password = "".join(os.environ.get("GMAIL_APP_PASSWORD", "").split())
        if not address or not password:
            raise MailError(
                "The secrets GMAIL_ADDRESS and GMAIL_APP_PASSWORD are not set. SETUP.md explains how, in step 4."
            )
        return cls(address, password)

    def __enter__(self) -> Mailbox:
        try:
            self._server = smtplib.SMTP(self.host, self.port, timeout=60)
            self._server.starttls(context=ssl.create_default_context())
            self._server.login(self.address, self._password)
        except smtplib.SMTPAuthenticationError:
            raise MailError(
                "Gmail did not accept the address and app password. Make a new app password at "
                "https://myaccount.google.com/apppasswords and save it again."
            ) from None
        except (OSError, smtplib.SMTPException) as error:
            raise MailError(f"Could not connect to Gmail: {_without_addresses(error)}") from None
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
            raise MailError(f"Gmail did not send it: {_without_addresses(error)}") from None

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


def _without_addresses(error: Exception) -> str:
    return re.sub(r"[^\s<>'\"(){}:;,]+@[^\s<>'\"(){}:;,]+", "(address)", str(error))
