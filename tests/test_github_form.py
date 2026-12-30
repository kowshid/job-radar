import asyncio
import json
from datetime import date

import httpx
import pytest

from fake_sites import Internet
from jobradar import issues, links
from jobradar.adding import Outcome

FORM = "### Career page links\r\n\r\nhttps://boards.greenhouse.io/acme\r\nBeta https://jobs.lever.co/beta\r\n"


@pytest.fixture
def github(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "me/job-radar")
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    calls = []

    def answer(request):
        calls.append((request.method, request.url.path, json.loads(request.content or "null")))
        if request.method != "GET":
            return httpx.Response(200, json={})
        form = lambda number, body, who="OWNER": {"number": number, "body": body, "author_association": who}
        return httpx.Response(200, json=[form(1, FORM), form(2, FORM, "NONE"), form(3, "just a note"), form(4, None)])

    client = issues.GitHub(httpx.MockTransport(answer))
    client.calls = calls
    return client


def test_form_adds_links_then_answers(github, tmp_path):
    internet = Internet()
    internet.add_greenhouse().post("acme", 1, "SRE")
    internet.sites["api.lever.co"] = lambda request: httpx.Response(404)
    list_file, answers = tmp_path / "links.csv", tmp_path / "answers.json"

    async def run():
        async with internet.web() as web:
            await issues.add_from_forms(github, list_file, answers, date(2026, 12, 29), web)

    asyncio.run(run())
    assert [link.company for link in links.load(list_file)] == ["Acme"]
    assert [call[0] for call in github.calls] == ["GET"]  # nothing is answered before the list is saved

    issues.reply(github, answers)
    comment, close = github.calls[1:]
    assert comment[:2] == ("POST", "/repos/me/job-radar/issues/1/comments")
    assert "Added Acme (Greenhouse, 1 open job)." in comment[2]["body"]
    assert "Not added: the page was not found (404)." in comment[2]["body"]
    assert close == ("PATCH", "/repos/me/job-radar/issues/1", {"state": "closed"})


def test_only_our_question_is_read():
    body = FORM + "\r\n### Another question\r\n\r\nhttps://ignored.com"
    assert "ignored" not in issues.links_text(body)


def test_answer_to_hundreds_of_links_stays_short_enough():
    good = [
        Outcome(f"https://a{n}.wd5.myworkdayjobs.com/Careers", True, "Added Acme (Workday, 12 open jobs).")
        for n in range(990)
    ]
    bad = [Outcome(f"https://b{n}.com/jobs", False, "Not added: could not connect to the site.") for n in range(10)]
    text = issues.answer(good + bad)
    assert text.startswith("- 990 links\n  Added.\n- https://b0.com/jobs\n  Not added")
    assert text.count("Not added") == 10

    text = issues.answer(bad * 200)
    assert len(text) < 65_536 and text.endswith("The list is too long to show.")
