import asyncio
import socket
from datetime import date
from zipfile import ZipFile

import httpx
import pytest

from fake_sites import Internet
from jobradar import adding, cli, links

TODAY = date(2026, 12, 29)


def add(text, internet, known=None):
    known = [] if known is None else known

    async def run():
        async with internet.web() as web:
            return await adding.add(links.parse(text), known, TODAY, web)

    return asyncio.run(run()), known


def test_reads_links_however_they_are_typed():
    text = """
    https://www.sentinelone.com/jobs
    - Corewell Health: https://spectrumhealth.wd5.myworkdayjobs.com/CorewellHealthCareers/
    2) SentinelOne, www.sentinelone.com/jobs greenhouse:sentinellabs
    [Acme](https://a.com/x), https://b.com/y.
    nothing here, not even me@mail.com
    """
    found = [(request.company, request.url, request.board) for request in links.parse(text)]
    assert found == [
        ("", "https://www.sentinelone.com/jobs", ""),
        ("Corewell Health", "https://spectrumhealth.wd5.myworkdayjobs.com/CorewellHealthCareers/", ""),
        ("SentinelOne", "https://www.sentinelone.com/jobs", "sentinellabs"),
        ("Acme", "https://a.com/x", ""),
        ("", "https://b.com/y", ""),
    ]


def test_adds_a_workday_link_and_finds_the_name():
    internet = Internet()
    internet.add_workday().post(1)
    (outcome,), known = add("https://acme.wd5.myworkdayjobs.com/en-US/Careers", internet)
    assert outcome.message == "Added Acme (Workday, 1 open job)."
    assert known[0].board == "acme.wd5.myworkdayjobs.com/Careers"
    assert known[0].added == "2026-12-29"


def test_finds_a_hidden_greenhouse_board_through_a_job_number():
    """This is how sentinelone.com works: its page never names the board "sentinellabs"."""
    internet = Internet()
    internet.add_greenhouse().post("sentinellabs", 7993160003, "Senior SRE")
    page = '<a href="https://www.sentinelone.com/jobs/?gh_jid=7993160003">Senior SRE</a>'
    internet.sites["www.sentinelone.com"] = lambda request: httpx.Response(200, html=page)
    (outcome,), known = add("https://www.sentinelone.com/jobs", internet)
    assert outcome.added
    assert (known[0].system, known[0].board) == ("greenhouse", "sentinellabs")


def test_finds_a_board_inside_a_page():
    internet = Internet()
    internet.sites["acme.com"] = lambda request: httpx.Response(
        200, html=r'<script>{"u":"https:\/\/jobs.lever.co\/acme"}</script>'
    )
    internet.sites["api.lever.co"] = lambda request: httpx.Response(200, json=[])
    (outcome,), known = add("Acme Inc https://acme.com/careers", internet)
    assert outcome.message == "Added Acme Inc (Lever, 0 open jobs)."
    assert known[0].board == "acme"


def test_same_company_twice():
    internet = Internet()
    internet.add_greenhouse().post("acme", 1, "SRE")
    _, known = add("https://boards.greenhouse.io/acme", internet)
    (again,), known = add("https://job-boards.greenhouse.io/acme/jobs/1", internet, known)
    assert again.message == "Already on the list as Acme."
    assert len(known) == 1


def test_same_company_twice_in_one_list():
    internet = Internet()
    internet.add_greenhouse().post("acme", 1, "SRE")
    outcomes, known = add("https://boards.greenhouse.io/acme\nAcme https://job-boards.greenhouse.io/acme", internet)
    assert [outcome.added for outcome in outcomes] == [True, False]
    assert len(known) == 1


def test_wrong_link_is_not_added():
    internet = Internet()
    internet.add_greenhouse()

    def no_such_site(request):
        raise httpx.ConnectError("") from socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    internet.sites["nowhere.example"] = no_such_site
    outcomes, known = add("https://boards.greenhouse.io/typo\nhttps://nowhere.example", internet)
    assert [outcome.message for outcome in outcomes] == [
        "Not added: the page was not found (404).",
        "Not added: there is no website at this address.",
    ]
    assert known == []


@pytest.mark.parametrize(
    "answer, reason",
    [
        (httpx.Response(403), "the site refused the request (403)"),
        (httpx.Response(503), "the site has a problem of its own (503)"),
    ],
)
def test_a_site_that_does_not_answer_is_saved_and_tried_again(answer, reason):
    internet = Internet()
    internet.sites["www.acme-labs.com"] = lambda request: answer
    (outcome,), known = add("https://www.acme-labs.com/careers", internet)
    assert outcome.message == f"Saved Acme Labs, but {reason}. It is tried again every night."
    assert known[0].system == "unknown"


CARD = '<div><h3>{0}</h3><p>Troy, MI</p><a href="/careers/{1}">View job</a></div>'
FOUR_JOBS = "<title>Careers | Acme Labs</title>" + "".join(
    CARD.format(title, number)
    for number, title in enumerate(["Software Engineer", "Tester", "Nurse", "Data Analyst"], 1)
)


def test_an_ordinary_page():
    internet = Internet()
    internet.add_page("https://www.acmelabs.com/careers", FOUR_JOBS)
    (outcome,), known = add("https://www.acmelabs.com/careers", internet)
    assert outcome.message == "Added Acme Labs (web page, 4 open jobs)."
    assert (known[0].system, known[0].board) == ("page", "")


def test_a_page_that_needs_a_browser():
    internet = Internet()
    internet.add_page(
        "https://www.acmelabs.com/careers", "<title>Acme Labs</title><div id=root></div>", drawn=[FOUR_JOBS]
    )
    (outcome,), known = add("https://www.acmelabs.com/careers", internet)
    assert outcome.message == "Added Acme Labs (web page in Chrome, 4 open jobs)."
    assert known[0].system == "chrome"


def test_a_site_that_only_a_browser_can_connect_to():
    internet = Internet()
    internet.drawn["https://acmelabs.com/careers"] = [FOUR_JOBS]
    (outcome,), known = add("https://acmelabs.com/careers", internet)
    assert outcome.message == "Added Acme Labs (web page in Chrome, 4 open jobs)."


def test_a_board_that_only_shows_up_in_a_browser():
    internet = Internet()
    internet.add_greenhouse().post("acmelabs", 1, "SRE")
    frame = ("https://job-boards.greenhouse.io/embed/job_board?for=acmelabs", "<h2>SRE</h2>")
    internet.add_page(
        "https://acmelabs.com/careers", "<div id=jobs></div>", drawn=[[("https://acmelabs.com/careers", ""), frame]]
    )
    (outcome,), known = add("https://acmelabs.com/careers", internet)
    assert (known[0].system, known[0].board) == ("greenhouse", "acmelabs")


def test_a_link_with_a_filter_only_stands_for_those_jobs():
    """Meijer's page shows the IT jobs. The Workday board that it also mentions has the jobs in its stores."""
    internet = Internet()
    internet.add_workday("meijer").post(1, "Cashier")
    board = '<a href="https://meijer.wd5.myworkdayjobs.com/Careers">Hourly jobs</a>'
    internet.sites["jobs.meijer.com"] = lambda request: httpx.Response(200, html=FOUR_JOBS + board)
    links = "https://jobs.meijer.com/jobs/?&filter[category]=Information+Technology"
    links += "\nhttps://jobs.meijer.com/jobs/?&filter[category]=College+Intern"
    outcomes, known = add(links, internet)
    assert [outcome.added for outcome in outcomes] == [True, True]
    assert [(link.system, link.board) for link in known] == [("page", ""), ("page", "")]

    _, known = add("https://jobs.meijer.com/jobs/", internet)
    assert known[0].board == "meijer.wd5.myworkdayjobs.com/Careers"

    internet.sites["jobs.meijer.com"] = lambda request: httpx.Response(200, html=board)
    _, known = add("https://jobs.meijer.com/jobs/?keyword=devops", internet)  # better too many jobs than none
    assert known[0].board == "meijer.wd5.myworkdayjobs.com/Careers"


def test_a_board_without_jobs_does_not_hide_the_jobs_on_the_page():
    """Some pages still mention a hiring system that the company stopped using."""
    internet = Internet()
    internet.sites["api.lever.co"] = lambda request: httpx.Response(200, json=[])
    internet.add_page("https://acmelabs.com/careers", FOUR_JOBS + "<!-- https://jobs.lever.co/acmelabs -->")
    _, known = add("https://acmelabs.com/careers", internet)
    assert known[0].system == "page"


def test_a_page_without_jobs_is_watched_in_chrome():
    """Nobody can tell yet how it will show a job, and Chrome sees both ways."""
    internet = Internet()
    internet.add_page("https://careers.acme-labs.com/jobs", "<h1>Work with us</h1>")
    (outcome,), known = add("https://careers.acme-labs.com/jobs", internet)
    assert outcome.message == "Added Acme Labs (web page in Chrome, no jobs found on it now)."


def test_one_odd_site_does_not_stop_the_others():
    internet = Internet()
    internet.add_page("https://a.com/careers", FOUR_JOBS)
    internet.sites["api.lever.co"] = lambda request: httpx.Response(200, json=[{"text": "A job without a number"}])
    outcomes, known = add("https://jobs.lever.co/odd\nhttps://a.com/careers", internet)
    assert [outcome.message for outcome in outcomes] == [
        "Saved Lever, but the site sent something unexpected (KeyError).",
        "Added A (web page, 4 open jobs).",
    ]
    assert [link.system for link in known] == ["unknown", "page"]


def test_tells_each_result_as_soon_as_it_is_there():
    internet = Internet()
    internet.add_page("https://a.com/careers", FOUR_JOBS)
    internet.add_page("https://b.com/careers", FOUR_JOBS)
    heard, known = [], []

    async def run():
        async with internet.web() as web:
            return await adding.add(
                links.parse("https://a.com/careers\nhttps://b.com/careers"), known, TODAY, web, heard.append
            )

    asyncio.run(run())
    assert len(heard) == 2
    assert [link.url for link in known] == ["https://a.com/careers", "https://b.com/careers"]


@pytest.mark.parametrize(
    "url, board, name",
    [
        ("https://careers.acme-labs.com/jobs", "", "Acme Labs"),
        ("https://acme.wd5.myworkdayjobs.com/Careers", "acme.wd5.myworkdayjobs.com/Careers", "Acme"),
        (
            "https://recruiting.ultipro.com/INF1010INFT/JobBoard/a1",
            "recruiting.ultipro.com/INF1010INFT/JobBoard/a1",
            "recruiting.ultipro.com INF1010I",
        ),
        ("https://recruitingbypaycor.com/career/x?clientId=8a78", "8a7883c686c4", "recruitingbypaycor.com 8a7883c6"),
        ("https://jobs.lever.co/acme-labs", "acme-labs", "Acme Labs"),
        ("https://career.acme.jobs/go/All-Jobs/3197201/", "", "Acme"),
        ("https://careers.acme/global/en/search-results", "", "Acme"),
        ("https://www.acme.co.uk/careers", "", "Acme"),
    ],
)
def test_names_of_last_resort(url, board, name):
    assert adding.name_from_address(url, board) == name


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
    assert adding.tidy_name(words) == name


def test_words_before_a_link_are_its_name():
    (request,) = links.parse("Acme careers page:https://acme.com/careers")
    assert (request.company, request.url, request.system) == ("Acme careers page", "https://acme.com/careers", "")


def test_brackets_in_a_link_belong_to_it():
    text = "https://jobs.acme.com/jobs/?&filter[category]=Information+Technology\nhttps://jobs.acme.com/jobs/?&filter[category]=Intern"
    assert [request.url for request in links.parse(text)] == text.split("\n")


def test_a_busy_site_is_added_with_a_note():
    internet = Internet()
    internet.sites["api.lever.co"] = lambda request: httpx.Response(503)
    (outcome,), known = add("https://jobs.lever.co/acme", internet)
    assert (
        outcome.message == "Added Acme (Lever, the first check failed because the site has a problem of its own (503))."
    )
    assert len(known) == 1


def test_list_survives_a_round_trip(tmp_path):
    path = tmp_path / "links.csv"
    link = links.Link('Smith, Jones & "Co"', "https://a.com", "lever", "smith", "2026-12-29")
    links.save(path, [link])
    assert links.load(path) == [link]


def test_list_edited_by_hand(tmp_path):
    path = tmp_path / "links.csv"
    path.write_text("company,url,system,board,added\n,https://a.com,Lever,smith,\nB,https://b.com,,,\n\n")
    first, second = links.load(path)
    assert (first.company, first.system) == ("smith", "lever")
    assert second.system == "unknown"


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
    (outcome,), known = add("https://www.acmelabs.com/careers", internet)
    assert (known[0].system, known[0].board) == ("workday", "acme.wd5.myworkdayjobs.com/Jobs")
    assert outcome.message.endswith("(Workday, 60 open jobs).")


def test_titles_are_the_same_with_and_without_accents():
    assert adding._plain("Gep\u00e4ck-Techniker (m/w/d)") == adding._plain("Gepack Techniker M W D 2")


@pytest.mark.parametrize("shown", [[3, 4, 5], [97, 98, 99]])
def test_a_page_with_only_some_jobs_of_the_board_stays_a_page(shown):
    internet = Internet()
    page_with_a_button(internet, shown, "" if shown[0] == 3 else "60 open jobs")
    _, known = add("https://www.acmelabs.com/careers", internet)
    assert known[0].system == "page"


def test_the_check_command(monkeypatch, capsys, tmp_path):
    internet = Internet()
    internet.add_page("https://www.acmelabs.com/careers", FOUR_JOBS)
    internet.add_workday()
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
    assert page.startswith(addresses[1]) and "Read as:   web page\n  Open jobs: 4\n" in page
    assert (
        board.startswith(addresses[2])
        and "Read as:   Workday (acme.wd5.myworkdayjobs.com/Jobs)\n  Open jobs: 0\n" in board
    )
    assert str(tmp_path) in saved
    with ZipFile(tmp_path / "check.zip") as file:
        assert file.read("02-www.acmelabs.com/page.html").decode() == FOUR_JOBS
