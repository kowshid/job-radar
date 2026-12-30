"""Does what the two forms on GitHub ask for: "Add career links" and "Remove companies".

A form is a GitHub issue. The work is done in two steps, so that nobody is told
"added" before the new list is really saved:

    issues-read     read the open forms, change the list, write down the answers
    issues-reply    post the answers and close the forms
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import httpx

from . import adding, links
from .text import count
from .web import Web

ADD, REMOVE = "### Career page links", "### Companies to remove"  # GitHub writes the question above the answer
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
LONGEST = 60_000  # GitHub takes no comments longer than 65,536 characters


class GitHub:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(
            base_url=f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}",
            headers={
                "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                "Accept": "application/vnd.github+json",
            },
            timeout=30,
            transport=transport,
        )

    def open_forms(self) -> list[dict]:
        answer = self._client.get("/issues", params={"state": "open", "per_page": 100, "direction": "asc"})
        answer.raise_for_status()
        return [
            issue
            for issue in answer.json()
            if any(question in (issue.get("body") or "") for question in (ADD, REMOVE))
            and "pull_request" not in issue
            and issue.get("author_association") in TRUSTED
        ]

    def reply_and_close(self, number: int, text: str) -> None:
        self._client.post(f"/issues/{number}/comments", json={"body": text}).raise_for_status()
        self._client.patch(f"/issues/{number}", json={"state": "closed"}).raise_for_status()


def under(question: str, body: str) -> str:
    """What was typed under a question of the form."""
    return body.replace("\r\n", "\n").partition(question)[2].split("\n### ", 1)[0]


async def read_forms(github: GitHub, links_file: Path, results_file: Path, today: date, web: Web) -> None:
    known = links.load(links_file)
    results = []
    for issue in github.open_forms():
        if ADD in issue["body"]:
            requests = links.parse(under(ADD, issue["body"]))
            text = answer(await adding.add(requests, known, today, web))
        else:
            companies = [line.strip() for line in under(REMOVE, issue["body"]).splitlines() if line.strip()]
            text = "\n".join(f"- {company}\n  {links.remove(known, company)}" for company in companies)
        results.append({"number": issue["number"], "text": text})
        print(text)
    links.save(links_file, known)
    results_file.write_text(json.dumps(results), encoding="utf-8")


def answer(outcomes: list[adding.Outcome]) -> str:
    """One item for each link. After hundreds of links, only the ones that need your attention."""

    def lines(some: list[adding.Outcome]) -> str:
        return "\n".join(f"- {outcome.url}\n  {outcome.message}" for outcome in some)

    text = lines(outcomes)
    if len(text) > LONGEST:
        others = [outcome for outcome in outcomes if not outcome.message.startswith("Added")]
        text = f"- {count(len(outcomes) - len(others), 'link')}\n  Added.\n{lines(others)}"
    if len(text) > LONGEST:
        text = text[:LONGEST].rsplit("\n- ", 1)[0] + "\n- And more\n  The list is too long to show."
    return text or "I found no links in this form."


def reply(github: GitHub, results_file: Path) -> None:
    for result in json.loads(results_file.read_text(encoding="utf-8")):
        github.reply_and_close(result["number"], result["text"])
