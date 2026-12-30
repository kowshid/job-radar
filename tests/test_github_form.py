import asyncio
import json
from datetime import date

import httpx
import pytest

from fake_sites import Internet
from jobradar import issues, links
from jobradar.adding import Outcome

FORM = "### Career page links\r\n\r\nhttps://boards.greenhouse.io/acme\r\nBeta https://jobs.lever.co/beta\r\n"
KNOWN = ["Initech", "Globex", "Umbrella"]
REMOVE = "### Companies to remove\r\n\r\nInitech\r\n\r\n- globex.com/careers\r\nHooli\r\n"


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
        forms = [form(1, FORM), form(2, FORM, "NONE"), form(3, "just a note"), form(4, None), form(5, REMOVE)]
        return httpx.Response(200, json=[*forms, form(6, REMOVE.replace("Initech", "Umbrella"), "NONE")])

    client = issues.GitHub(httpx.MockTransport(answer))
    client.calls = calls
    return client


def test_forms_change_the_list_then_get_an_answer(github, tmp_path):
    internet = Internet()
    internet.add_greenhouse().post("acme", 1, "SRE")
    internet.sites["api.lever.co"] = lambda request: httpx.Response(404)
    list_file, answers = tmp_path / "links.csv", tmp_path / "answers.json"
    links.save(list_file, [links.Link(name, f"https://{name}.com/careers", "page", "", "") for name in KNOWN])

    async def run():
        async with internet.web() as web:
            await issues.read_forms(github, list_file, answers, date(2026, 12, 29), web)

    asyncio.run(run())
    assert [link.company for link in links.load(list_file)] == ["Umbrella", "Acme"]
    assert [call[0] for call in github.calls] == ["GET"]  # nothing is answered before the list is saved

    issues.reply(github, answers)
    comment, close, second_comment, second_close = github.calls[1:]
    assert comment[:2] == ("POST", "/repos/me/job-radar/issues/1/comments")
    assert "Added Acme (Greenhouse, 1 open job)." in comment[2]["body"]
    assert "Not added: the page was not found (404)." in comment[2]["body"]
    assert close == ("PATCH", "/repos/me/job-radar/issues/1", {"state": "closed"})
    assert second_comment[1] == "/repos/me/job-radar/issues/5/comments"
    assert [line[2:16] for line in second_comment[2]["body"].splitlines()[1::2]] == [
        "Removed Initec",
        "Removed Globex",
        "Not removed: n",
    ]
    assert second_close[1:] == ("/repos/me/job-radar/issues/5", {"state": "closed"})


def test_only_our_question_is_read():
    body = FORM + "\r\n### Another question\r\n\r\nhttps://ignored.com"
    assert "ignored" not in issues.under(issues.ADD, body)


@pytest.mark.parametrize(
    "wanted, left, says",
    [
        ("initech", ["Globex", "Umbrella"], "Removed Initech."),
        ("https://initech.com/careers/", ["Globex", "Umbrella"], "Removed Initech."),
        ("Initech https://initech.com/careers", ["Globex", "Umbrella"], "Removed Initech."),
        ("Init", KNOWN, "Not removed: no company on the list has this name or link. Do you mean Initech?"),
        ("Hooli", KNOWN, "Not removed: no company on the list has this name or link."),
    ],
)
def test_remove_by_name_or_link(wanted, left, says):
    known = [links.Link(name, f"https://{name}.com/careers", "page", "", "") for name in KNOWN]
    assert links.remove(known, wanted).startswith(says)
    assert [link.company for link in known] == left


def test_two_companies_with_the_same_name_need_the_link():
    known = [links.Link("Meijer", f"https://jobs.meijer.com/{part}", "page", "", "") for part in ("it", "shops")]
    assert links.remove(known, "Meijer") == "Not removed: 2 companies have this name. Use the link instead."
    links.remove(known, "https://jobs.meijer.com/it")
    assert [link.url for link in known] == ["https://jobs.meijer.com/shops"]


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
