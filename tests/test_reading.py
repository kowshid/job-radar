"""How a link is read for the first time: which hiring system it has, and what the company is called."""

import asyncio
import socket
from zipfile import ZipFile

import httpx
import pytest

from fake_sites import Internet
from jobradar import cli, links, reading
from jobradar.models import SourceError


def read(text, internet):
    """Read each link. Returns the links, and for each one its jobs, or what went wrong."""
    found = [links.Link(one.url, one.company, one.system or "unknown", one.board) for one in links.parse(text)]

    async def one(link, web):
        try:
            return await reading.read_link(link, web)
        except SourceError as error:
            return str(error)

    async def run():
        async with internet.web() as web:
            return await asyncio.gather(*(one(link, web) for link in found))

    return found, asyncio.run(run())


def how(link):
    return link.system, link.board


def test_a_workday_link_and_the_name():
    internet = Internet()
    internet.add_workday().post(1)
    (link,), (jobs,) = read("https://acme.wd5.myworkdayjobs.com/en-US/Careers", internet)
    assert (link.name, len(jobs)) == ("Acme", 1)
    assert how(link) == ("workday", "acme.wd5.myworkdayjobs.com/Careers")


def test_finds_a_hidden_greenhouse_board_through_a_job_number():
    """This is how sentinelone.com works: its page never names the board "sentinellabs"."""
    internet = Internet()
    internet.add_greenhouse().post("sentinellabs", 7993160003, "Senior SRE")
    page = '<a href="https://www.sentinelone.com/jobs/?gh_jid=7993160003">Senior SRE</a>'
    internet.sites["www.sentinelone.com"] = lambda request: httpx.Response(200, html=page)
    (link,), _ = read("https://www.sentinelone.com/jobs", internet)
    assert how(link) == ("greenhouse", "sentinellabs")


def test_finds_a_board_inside_a_page():
    internet = Internet()
    internet.sites["acme.com"] = lambda request: httpx.Response(
        200, html=r'<script>{"u":"https:\/\/jobs.lever.co\/acme"}</script>'
    )
    internet.sites["api.lever.co"] = lambda request: httpx.Response(200, json=[])
    (link,), (jobs,) = read("Acme Inc https://acme.com/careers", internet)
    assert (link.name, how(link), jobs) == ("Acme Inc", ("lever", "acme"), [])


def test_a_company_that_moved_to_another_system_is_found_again():
    internet = Internet()
    internet.add_greenhouse()
    internet.sites["acme.com"] = lambda request: httpx.Response(200, html="https://jobs.lever.co/acme")
    internet.sites["api.lever.co"] = lambda request: httpx.Response(200, json=[])
    link = links.Link("https://acme.com/careers", "Acme", "greenhouse", "gone")

    async def run():
        async with internet.web() as web:
            return await reading.read_link(link, web)

    assert asyncio.run(run()) == []
    assert how(link) == ("lever", "acme")


def test_a_wrong_link():
    internet = Internet()
    internet.add_greenhouse()

    def no_such_site(request):
        raise httpx.ConnectError("") from socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    internet.sites["nowhere.example"] = no_such_site
    _, problems = read("https://boards.greenhouse.io/typo\nhttps://nowhere.example", internet)
    assert problems == ["the page was not found (404)", "there is no website at this address"]


@pytest.mark.parametrize(
    "answer, reason",
    [
        (httpx.Response(403), "the site refused the request (403)"),
        (httpx.Response(503), "the site has a problem of its own (503)"),
    ],
)
def test_a_site_that_does_not_answer_stays_unknown(answer, reason):
    internet = Internet()
    internet.sites["www.acme-labs.com"] = lambda request: answer
    (link,), (problem,) = read("https://www.acme-labs.com/careers", internet)
    assert (link.name, link.system, problem) == ("Acme Labs", "unknown", reason)


CARD = '<div><h3>{0}</h3><p>Troy, MI</p><a href="/careers/{1}">View job</a></div>'
FOUR_JOBS = "<title>Careers | Acme Labs</title>" + "".join(
    CARD.format(title, number)
    for number, title in enumerate(["Software Engineer", "Tester", "Nurse", "Data Analyst"], 1)
)


def test_an_ordinary_page():
    internet = Internet()
    internet.add_page("https://www.acmelabs.com/careers", FOUR_JOBS)
    (link,), (jobs,) = read("https://www.acmelabs.com/careers", internet)
    assert (link.name, how(link), len(jobs)) == ("Acme Labs", ("page", ""), 4)


def test_a_page_that_needs_a_browser():
    internet = Internet()
    internet.add_page(
        "https://www.acmelabs.com/careers", "<title>Acme Labs</title><div id=root></div>", drawn=[FOUR_JOBS]
    )
    (link,), (jobs,) = read("https://www.acmelabs.com/careers", internet)
    assert (link.name, how(link), len(jobs)) == ("Acme Labs", ("chrome", ""), 4)


def test_a_site_that_only_a_browser_can_connect_to():
    internet = Internet()
    internet.drawn["https://acmelabs.com/careers"] = [FOUR_JOBS]
    (link,), (jobs,) = read("https://acmelabs.com/careers", internet)
    assert (link.name, how(link), len(jobs)) == ("Acme Labs", ("chrome", ""), 4)


def test_a_board_that_only_shows_up_in_a_browser():
    internet = Internet()
    internet.add_greenhouse().post("acmelabs", 1, "SRE")
    frame = ("https://job-boards.greenhouse.io/embed/job_board?for=acmelabs", "<h2>SRE</h2>")
    internet.add_page(
        "https://acmelabs.com/careers", "<div id=jobs></div>", drawn=[[("https://acmelabs.com/careers", ""), frame]]
    )
    (link,), _ = read("https://acmelabs.com/careers", internet)
    assert how(link) == ("greenhouse", "acmelabs")


def test_a_link_with_a_filter_only_stands_for_those_jobs():
    """Meijer's page shows the IT jobs. The Workday board that it also mentions has the jobs in its stores."""
    internet = Internet()
    internet.add_workday("meijer").post(1, "Cashier")
    board = '<a href="https://meijer.wd5.myworkdayjobs.com/Careers">Hourly jobs</a>'
    internet.sites["jobs.meijer.com"] = lambda request: httpx.Response(200, html=FOUR_JOBS + board)
    (link,), _ = read("https://jobs.meijer.com/jobs/?&filter[category]=Information+Technology", internet)
    assert how(link) == ("page", "")

    (link,), _ = read("https://jobs.meijer.com/jobs/", internet)
    assert link.board == "meijer.wd5.myworkdayjobs.com/Careers"

    internet.sites["jobs.meijer.com"] = lambda request: httpx.Response(200, html=board)
    (link,), _ = read("https://jobs.meijer.com/jobs/?keyword=devops", internet)  # better too many jobs than none
    assert link.board == "meijer.wd5.myworkdayjobs.com/Careers"


def test_a_board_without_jobs_does_not_hide_the_jobs_on_the_page():
    """Some pages still mention a hiring system that the company stopped using."""
    internet = Internet()
    internet.sites["api.lever.co"] = lambda request: httpx.Response(200, json=[])
    internet.add_page("https://acmelabs.com/careers", FOUR_JOBS + "<!-- https://jobs.lever.co/acmelabs -->")
    (link,), _ = read("https://acmelabs.com/careers", internet)
    assert link.system == "page"


def test_a_page_without_jobs_is_watched_in_chrome():
    """Nobody can tell yet how it will show a job, and Chrome sees both ways."""
    internet = Internet()
    internet.add_page("https://careers.acme-labs.com/jobs", "<h1>Work with us</h1>")
    (link,), (jobs,) = read("https://careers.acme-labs.com/jobs", internet)
    assert (link.name, link.system, jobs) == ("Acme Labs", "chrome", [])


@pytest.mark.parametrize(
    "words, name",
    [
        ("Welcome to S4 Consultants", "S4 Consultants"),
        ("Search Jobs at Infinite Computer Solutions", "Infinite Computer Solutions"),
        ("General Motors Careers", "General Motors"),
        ("Experis Job Openings", "Experis"),
        ("Hireskil ATS Portal", "Hireskil"),
        ("Pioneer Digital Technologies.", "Pioneer Digital Technologies"),
        ("Steelcase Inc.", "Steelcase Inc."),
        ("BDO USA, P.C.", "BDO USA, P.C."),
        ("Careers", ""),
        ("", ""),
    ],
)
def test_names_without_the_words_around_them(words, name):
    assert reading.tidy_name(words) == name


def page_with_a_button(internet, shown, more=""):
    """Three jobs on a page of their own, each with a button that leads to a board of 60 jobs."""
    board = internet.add_workday()
    for number in range(60):
        board.post(number, f"Software Engineer {number}")
    links = "".join(f'<li><a href="/jobs/{n}/software-engineer-{n}">Software Engineer {n}</a></li>' for n in shown)
    internet.add_page("https://www.acmelabs.com/careers", f"<title>Acme Labs</title><p>{more}</p><ul>{links}</ul>")
    for number in shown:
        button = f'<a href="https://acme.wd5.myworkdayjobs.com/Jobs/job/Troy/x_R{number}/apply">Apply</a>'
        internet.add_page(f"https://www.acmelabs.com/jobs/{number}/software-engineer-{number}", button)


def test_finds_the_board_behind_the_button_of_a_job():
    internet = Internet()
    page_with_a_button(internet, [3, 4, 5], "Showing 1 to 3 of 60 matching jobs")
    (link,), (jobs,) = read("https://www.acmelabs.com/careers", internet)
    assert (how(link), len(jobs)) == (("workday", "acme.wd5.myworkdayjobs.com/Jobs"), 60)


def test_titles_are_the_same_with_and_without_accents():
    assert reading._plain("Gep\u00e4ck-Techniker (m/w/d)") == reading._plain("Gepack Techniker M W D 2")


@pytest.mark.parametrize("shown", [[3, 4, 5], [97, 98, 99]])
def test_a_page_with_only_some_jobs_of_the_board_stays_a_page(shown):
    internet = Internet()
    page_with_a_button(internet, shown, "" if shown[0] == 3 else "60 open jobs")
    (link,), _ = read("https://www.acmelabs.com/careers", internet)
    assert link.system == "page"


def test_the_check_command(monkeypatch, capsys, tmp_path):
    internet = Internet()
    internet.add_page("https://www.acmelabs.com/careers", FOUR_JOBS.replace("Troy, MI", "Pune, India", 1))
    internet.add_workday()
    monkeypatch.setenv("JOBRADAR_DATA", str(tmp_path))
    monkeypatch.setattr(cli, "Web", internet.web)
    monkeypatch.setattr(cli, "SEEN", tmp_path / "check.zip")
    addresses = [
        "https://gone.example/jobs",
        "https://www.acmelabs.com/careers",
        "https://acme.wd5.myworkdayjobs.com/Jobs",
    ]
    assert cli.main(["check", "--save", *addresses]) == 1
    gone, page, board, saved = capsys.readouterr().out.strip().split("\n\n")
    assert gone.startswith(addresses[0]) and "Problem:" in gone
    assert (
        page.startswith(addresses[1])
        and "Read as:   web page\n  Open jobs: 4\n  Abroad:    1, and these are left out\n" in page
    )
    assert (
        board.startswith(addresses[2])
        and "Read as:   Workday (acme.wd5.myworkdayjobs.com/Jobs)\n  Open jobs: 0\n" in board
    )
    assert str(tmp_path) in saved
    with ZipFile(tmp_path / "check.zip") as file:
        assert "Pune, India" in file.read("02-www.acmelabs.com/page.html").decode()
