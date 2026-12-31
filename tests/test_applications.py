"""The tracker: what is saved, who can see it, and how it finds the company and the position of a job."""

import asyncio
import json
import threading
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from conftest import FROM_THE_PAGE, ME, PASSWORD, log_in
from fake_sites import Internet

from jobradar import applications, cli, files, job_page, people, website
from jobradar.applications import ApplicationError, job_key, load
from jobradar.links import Link
from jobradar.models import SourceError
from jobradar.store import Store

YOU = "you@example.com"
PATH = "/api/applications"
JOB = {"company": "Acme", "title": "SRE", "place": "Troy, MI", "url": "https://acme.com/jobs/1", "posted": ""}
REPORT = {
    "day": "2026-12-30",
    "links": 1,
    "problems": [],
    "open_jobs": 5,
    "most_per_site": 100,
    "cut": [],
    "jobs": [JOB],
}


@pytest.fixture
def mine(tmp_path):
    return applications.path_for(tmp_path / "private/applications", ME)


# What is saved


def test_the_file_is_a_table_that_only_its_owner_can_read(mine):
    applications.add(mine, "https://acme.com/jobs/1", "2026-12-30", " Acme,  Inc. ", "Site Reliability\nEngineer")
    applications.add(mine, "https://globex.com/2", "2026-12-28")
    notes = 'Call "Dana"  \n\nJan 5'
    applications.change(mine, "https://acme.com/jobs/1", status="Interview", notes=notes)
    assert mine.read_text() == (
        "day,company,position,status,notes,link\n"
        "2026-12-28,,,Applied,,https://globex.com/2\n"
        '2026-12-30,"Acme, Inc.",Site Reliability Engineer,Interview,"Call ""Dana""\n\nJan 5",https://acme.com/jobs/1\n'
    )
    assert mine.name == "me@example.com.csv"
    assert (mine.stat().st_mode & 0o777, mine.parent.stat().st_mode & 0o777) == (0o600, 0o700)
    newest, _ = load(mine)
    assert (newest.company, newest.notes) == ("Acme, Inc.", 'Call "Dana"\n\nJan 5')


def test_the_newest_come_first(mine):
    for number, day in enumerate(["2026-12-30", "2026-12-31", "2026-12-29", "2026-12-31"]):
        applications.add(mine, f"https://acme.com/{number}", day)
    assert [one.link[-1] for one in load(mine)] == ["3", "1", "0", "2"]


def test_each_person_has_a_file_that_nobody_elses_name_leads_to(tmp_path):
    emails = ["a.b@x.com", "a-b@x.com", "a/b@x.com", "../users@x.com", "a%2Fb@x.com", "a+b@x.com"]
    paths = {applications.path_for(tmp_path, email) for email in emails}
    assert len(paths) == len(emails) and all(path.parent == tmp_path for path in paths)


def test_a_file_that_was_saved_with_excel(mine):
    files.write(
        mine, "\ufeffday,company,position,status,notes,link\r\n12/28/2026,Acme,SRE,waiting,,https://acme.com/1\r\n"
    )
    (one,) = load(mine)
    assert (one.day, one.status, one.company) == ("2026-12-28", "Applied", "Acme")


def test_a_file_that_it_does_not_understand_stays_the_way_it_is(mine):
    files.write(mine, "day;company;position;status;notes;link\n2026-12-28;Acme;SRE;Applied;;https://acme.com/1\n")
    before = mine.read_text()
    with pytest.raises(ApplicationError, match="can't read me@example.com.csv. Its first line should be day,company,"):
        applications.add(mine, "https://acme.com/2")
    assert mine.read_text() == before


def test_a_spreadsheet_app_runs_nothing_that_a_page_or_a_person_wrote(mine):
    link, notes = (
        applications.add(mine, "https://acme.com/1", position="=HYPERLINK(1)").link,
        "- called Dana\n- waiting",
    )
    applications.change(mine, link, notes=notes)
    assert ",,'=HYPERLINK(1),Applied,\"'- called Dana\n- waiting\"," in mine.read_text()
    assert [(one.position, one.notes) for one in load(mine)] == [("=HYPERLINK(1)", notes)]


@pytest.mark.parametrize(
    "first, second",
    [
        ("https://www.acme.com/jobs/1/", "http://acme.com/jobs/1?utm_source=email&utm_medium=x"),
        ("https://careers.ibm.com/JobDetail?jobId=12&source=WEB", "https://careers.ibm.com/JobDetail?jobId=12"),
        ("https://www.linkedin.com/jobs/view/40/?trackingId=a%3D&refId=b", "https://www.linkedin.com/jobs/view/40"),
        ("https://www.linkedin.com/comm/jobs/view/40/?midToken=a&trkEmail=b", "https://www.linkedin.com/jobs/view/40"),
        ("https://www.linkedin.com/jobs/view/sre-at-acme-2-40?position=1", "https://www.linkedin.com/jobs/view/40"),
        (
            "https://www.linkedin.com/jobs/search/?currentJobId=40&keywords=sre",
            "https://www.linkedin.com/jobs/view/40/",
        ),
        ("https://www.indeed.com/jobs?q=sre&vjk=0ab1", "https://www.indeed.com/viewjob?jk=0ab1&from=serp&tk=1"),
        ("I applied here: https://acme.com/jobs/1.", "acme.com/jobs/1"),
    ],
)
def test_the_same_job_only_once(mine, first, second):
    applications.add(mine, first)
    with pytest.raises(ApplicationError, match="in your tracker already"):
        applications.add(mine, second)
    applications.remove(mine, second)
    assert load(mine) == []
    with pytest.raises(ApplicationError, match="not in your tracker any more"):
        applications.remove(mine, second)


def test_other_jobs_of_the_same_site_are_different():
    links = [
        "https://a.com/?id=1",
        "https://a.com/?id=2",
        "https://a.com/#/job/1",
        "https://a.com/#/job/2",
        "https://a.com/1",
    ]
    assert len({job_key(link) for link in links}) == len(links)


@pytest.mark.parametrize(
    "link",
    [
        "",
        "hello",
        "javascript:alert(1)",
        "http://localhost:5001/x",
        "http://127.0.0.1/x",
        "https://a.com/1 https://a.com/2",
    ],
)
def test_it_needs_a_real_link(mine, link):
    with pytest.raises(ApplicationError, match="I need the link of one job"):
        applications.add(mine, link)
    assert not mine.exists()


def test_a_link_stays_the_way_it_was_typed(mine):
    link = "https://acme.com/jobs/driver's-helper-(contract)/12?a=1&utm_source=x"
    assert applications.add(mine, link).link == link


def test_wrong_parts_change_nothing(mine):
    link = applications.add(mine, "https://acme.com/1").link
    before, tomorrow = mine.read_text(), datetime.now(timezone.utc).date() + timedelta(days=1)
    for wrong in (
        {"status": "Hired"},
        {"day": "soon"},
        {"day": str(tomorrow + timedelta(days=1))},
        {"notes": "x" * 2001},
    ):
        with pytest.raises(ApplicationError):
            applications.change(mine, link, **wrong)
    assert mine.read_text() == before
    assert len(applications.change(mine, link, position="x" * 300).position) == 200  # a page can have a very long title
    assert applications.change(mine, link, day=str(tomorrow)).day == str(tomorrow)  # in Asia, it is tomorrow already


# On the website


def test_applications_on_the_website(client, store):
    send = lambda method, **parts: client.open(PATH, method=method, json=parts, headers=FROM_THE_PAGE)
    assert client.get(PATH).json == {"statuses": ["Applied", "Interview", "Offer", "Rejected"], "applications": []}
    added = send("POST", link="https://acme.com/jobs/7", day="2026-12-30").json
    assert added["day"] == "2026-12-30" and added["status"] == "Applied" and added["company"] == ""
    changed = send("PATCH", link="https://acme.com/jobs/7", company="Acme", status="Offer", notes="Until Jan 8").json
    assert client.get(PATH).json["applications"] == [changed]
    assert (changed["company"], changed["status"], changed["notes"]) == ("Acme", "Offer", "Until Jan 8")
    answer = send("POST", link="https://acme.com/jobs/7")
    assert (answer.status_code, answer.json) == (400, {"error": "This job is in your tracker already."})
    assert send("PATCH", link="https://acme.com/jobs/7", status="Hired").status_code == 400
    assert send("PATCH", link="https://acme.com/jobs/8", status="Offer").status_code == 400
    assert client.post(PATH, json={"link": "https://acme.com/jobs/9"}).status_code == 403  # from another website
    assert send("DELETE", link="https://acme.com/jobs/7").status_code == 200
    assert client.get(PATH).json["applications"] == []


def test_nobody_sees_the_applications_of_somebody_else(client, store):
    people.add(store.private / "users.txt", YOU, PASSWORD)
    other = client.application.test_client()
    log_in(other, YOU)
    client.post(PATH, json={"link": JOB["url"]}, headers=FROM_THE_PAGE)
    store.save_report("michigan", REPORT)
    applied = [one.get("/api/lists/michigan/nights/2026-12-30").json["jobs"][0]["applied"] for one in (client, other)]
    assert applied == [True, False]
    assert other.get(PATH).json["applications"] == []
    for method in ("PATCH", "DELETE"):
        answer = other.open(PATH, method=method, json={"link": JOB["url"], "notes": "x"}, headers=FROM_THE_PAGE)
        assert answer.status_code == 400
    assert other.post(f"{PATH}/look", json={"link": JOB["url"]}, headers=FROM_THE_PAGE).status_code == 400
    assert len(client.get(PATH).json["applications"]) == 1


def test_the_company_and_the_position_can_come_from_the_page(client, store, monkeypatch):
    asked, answers = [], [{"company": "Acme", "position": "SRE", "problem": ""}, {"problem": "the site has a problem"}]

    def run(command, **options):
        asked.append((command[1:], options["env"]["JOBRADAR_DATA"]))
        return website.subprocess.CompletedProcess(command, 0, json.dumps(answers.pop(0)) if answers else "")

    monkeypatch.setattr(website.subprocess, "run", run)
    link = "https://acme.com/jobs/7"
    look = lambda: client.post(f"{PATH}/look", json={"link": link}, headers=FROM_THE_PAGE).json
    client.post(PATH, json={"link": link, "position": "My own words"}, headers=FROM_THE_PAGE)
    answer = look()
    assert (answer["application"]["company"], answer["application"]["position"]) == ("Acme", "My own words")
    assert asked == [(["-m", "jobradar", "job", link], str(store.folder.resolve()))]
    assert look()["problem"] == "the site has a problem"
    assert look()["problem"] == "the page could not be read"  # the program said nothing at all


# Which job is behind a link


def look_up(link, internet, store):
    async def run():
        async with internet.web() as web:
            return await job_page.look_up(link, store, web)

    return asyncio.run(run())


@pytest.fixture
def empty(tmp_path):
    return Store(tmp_path)


def posting(**parts):
    return f'<script type="application/ld+json">{json.dumps({"@type": "JobPosting", **parts})}</script>'


def test_a_job_that_job_radar_found_itself(empty):
    files.write(empty.lists_folder / "michigan.txt", "Acme https://acme.com\n")
    empty.save_report("michigan", REPORT)
    internet = Internet()
    found = look_up("https://acme.com/jobs/1?utm_source=email", internet, empty)
    assert (found.company, found.position, sum(internet.requests.values())) == ("Acme", "SRE", 0)


def test_a_page_that_describes_its_job(empty):
    internet = Internet()
    html = posting(
        title="Cloud Engineer &amp; Fixer", hiringOrganization={"name": "Acme Careers"}, datePosted="2026-12-01"
    )
    internet.add_page("https://jobs.example.com/12", f"<title>Something else</title>{html}")
    assert look_up("https://jobs.example.com/12", internet, empty) == job_page.Found("Acme", "Cloud Engineer & Fixer")
    internet.add_page("https://acme.com/jobs", posting(title="SRE") + posting(title="Nurse"))  # this is a list
    assert look_up("https://acme.com/jobs", internet, empty).position == ""


def test_the_name_on_the_list_comes_first(empty):
    """Workday often has the name of a department there."""
    board = "gfs.wd5.myworkdayjobs.com/usjobs"
    empty.remember([Link("https://www.gfs.com/careers", "Gordon Food Service", "workday", board)])
    files.write(
        empty.lists_folder / "michigan.txt", "https://www.gfs.com/careers\nIBM https://www.ibm.com/careers/search\n"
    )
    internet = Internet()
    link = f"https://{board.replace('/', '/en-US/')}/job/Wyoming-MI/DevOps-Engineer_R-7"
    internet.add_page(link, posting(title="DevOps Engineer", hiringOrganization={"name": "0100 GFS Holding"}))
    assert look_up(link, internet, empty).company == "Gordon Food Service"
    internet.add_page(
        "https://careers.ibm.com/job/12", posting(title="SRE", hiringOrganization="International Business")
    )
    assert look_up("https://careers.ibm.com/job/12", internet, empty).company == "IBM"


@pytest.mark.parametrize(
    "link, title, company, position",
    [
        ("job-boards.greenhouse.io/zetaglobal/jobs/58", "Job Application for SRE at Zeta Global", "Zeta Global", "SRE"),
        ("jobs.ashbyhq.com/g2i/81872f0a", "DevOps Engineer @ G2i Inc.", "G2i Inc.", "DevOps Engineer"),
        (
            "jobs.lever.co/palantir/f414",
            "Palantir Technologies - Data Engineer",
            "Palantir Technologies",
            "Data Engineer",
        ),
        (
            "www.dice.com/job-detail/62ab",
            "Data Engineer - Robert Half - Lansing, MI, US",
            "Robert Half",
            "Data Engineer",
        ),
        (
            "careers-acme.icims.com/jobs/12/job",
            "Data Engineer in Troy, Michigan | Careers at Acme",
            "Acme",
            "Data Engineer",
        ),
        (
            "careers.capgemini.com/job/Atlanta/14/",
            "Data Engineer Job Details | Capgemini",
            "Capgemini",
            "Data Engineer",
        ),
        ("www.acme-labs.com/careers/12", "Data Engineer - Backend | Acme Labs", "Acme Labs", "Data Engineer"),
        ("www.acme-labs.com/careers", "Careers | Acme Labs", "Acme Labs", ""),
        ("acme.bamboohr.com/careers/45", "BambooHR", "", ""),
    ],
)
def test_the_title_of_a_page(empty, link, title, company, position):
    internet = Internet()
    internet.add_page(f"https://{link}", f"<title>{title}</title><h1>Welcome</h1>")
    assert look_up(f"https://{link}", internet, empty) == job_page.Found(company, position)


def test_the_heading_of_a_page_tells_where_the_position_starts(empty):
    internet, link = Internet(), "https://jobs.smartrecruiters.com/BEUMERGroup1/7440"
    internet.add_page(link, "<title>BEUMER Group Data Engineer | SmartRecruiters</title><h1>Data Engineer</h1>")
    assert look_up(link, internet, empty) == job_page.Found("BEUMER Group", "Data Engineer")


@pytest.mark.parametrize(
    "link, company, position",
    [
        (
            "acme.wd5.myworkdayjobs.com/en-US/Careers/job/Troy-MI/IT-Support-Analyst-2_R-1234",
            "Acme",
            "IT Support Analyst 2",
        ),
        ("www.experis.com/en/job/4224/it-support-analyst-nj-", "Experis", "IT Support Analyst"),
        ("careers-acme.icims.com/jobs/1234/devops-engineer/job", "", "DevOps Engineer"),
        ("eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/354911", "", ""),
    ],
)
def test_the_address_helps_when_the_page_can_not_be_read(empty, link, company, position):
    internet = Internet()
    internet.sites[link.split("/")[0]] = lambda request: httpx.Response(403)
    found = look_up(f"https://{link}", internet, empty)
    assert found == job_page.Found(company, position, "the site refused the request (403)")


def test_a_page_that_checks_for_a_person_says_nothing_about_the_job():
    with pytest.raises(SourceError, match="says no to programs"):
        job_page._on_the_page("https://acme.com/1", "<title>Just a moment...</title><body>Checking your browser</body>")


@pytest.mark.parametrize("site, name", [("www.linkedin.com", "LinkedIn"), ("indeed.com", "Indeed")])
def test_sites_that_do_not_want_programs_are_not_asked(empty, site, name):
    internet = Internet()
    found = look_up(f"https://{site}/jobs/view/12", internet, empty)
    assert found == job_page.Found(problem=f"{name} doesn't let programs read its pages")
    assert sum(internet.requests.values()) == 0


def test_the_job_command(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("JOBRADAR_DATA", str(tmp_path))
    assert cli.main(["job", "https://www.linkedin.com/jobs/view/12"]) == 0
    assert json.loads(capsys.readouterr().out)["problem"].startswith("LinkedIn")


# In a browser


def test_the_tracker_in_a_browser(store, monkeypatch):
    """The way two people use it."""
    from playwright.sync_api import Error, expect, sync_playwright
    from werkzeug.serving import make_server

    found = {"company": "Globex", "position": "Cloud Engineer", "problem": ""}
    looks = [found, {"company": "", "position": "", "problem": "LinkedIn doesn't let programs read its pages"}]
    monkeypatch.setattr(website, "_look_up", lambda store, link: looks.pop(0))
    people.add(store.private / "users.txt", YOU, PASSWORD)
    nurse = {**JOB, "title": "Nurse", "url": "https://acme.com/jobs/2"}
    store.save_report("michigan", {**REPORT, "jobs": [JOB, nurse]})
    server = make_server("127.0.0.1", 0, website.create(store.folder, secure=False), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    problems = []

    def enter(browser, email):
        page = browser.new_page(base_url=f"http://127.0.0.1:{server.server_port}")
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto("/#jobs/michigan")
        page.get_by_label("Email").fill(email)
        page.get_by_label("Password").fill(PASSWORD)
        page.get_by_role("button", name="Log in").click()
        page.get_by_role("link", name="Michigan").click()
        return page

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", chromium_sandbox=False)
        except Error:
            pytest.skip("there is no Chrome here")
        page = enter(browser, ME)

        # The button next to a new job
        page.get_by_role("button", name="Mark as applied: SRE at Acme").click()
        page.get_by_role("button", name="Undo: SRE at Acme").click()
        page.get_by_role("button", name="Mark as applied: SRE at Acme").click()
        page.get_by_text("Acme 1 job").click()  # the nurse is under the other new jobs
        page.get_by_role("button", name="Mark as applied: Nurse at Acme").click()
        expect(page.get_by_role("link", name="Applied", exact=True)).to_have_count(2)
        page.reload()
        expect(page.get_by_role("link", name="Applied", exact=True)).to_have_count(1)  # the other one is folded
        page.get_by_role("link", name="Applications").click()
        strips = page.locator(".applications li")
        expect(strips).to_have_count(2)
        expect(strips.first).to_contain_text("Nurse")

        # Only a link
        page.get_by_label("Link of the job").fill("https://globex.com/jobs/9")
        page.keyboard.press("Enter")
        expect(page.get_by_role("link", name="Cloud Engineer")).to_have_attribute("href", "https://globex.com/jobs/9")
        expect(strips.first).to_contain_text("Globex")
        page.get_by_label("Link of the job").fill("https://globex.com/jobs/9?utm_source=x")
        page.get_by_role("button", name="Add").click()
        expect(page.get_by_text("This job is in your tracker already.")).to_be_visible()
        page.get_by_label("Link of the job").fill("https://www.linkedin.com/jobs/view/12")
        page.get_by_label("Applied on").fill("2026-12-20")
        page.get_by_role("button", name="Add").click()
        expect(strips.last).to_contain_text("Job on linkedin.com")
        expect(strips.last).to_contain_text("read its pages. Add the position and the company with Edit.")

        # Changes
        page.get_by_role("button", name="Edit Job on linkedin.com").click()
        strips.last.get_by_label("Position").fill("Data Analyst")
        strips.last.get_by_label("Company").fill("Initech")
        page.get_by_role("button", name="Save").click()
        expect(strips.last).to_contain_text("Data Analyst")
        page.get_by_label("Notes for Data Analyst").fill("Call Dana")
        expect(strips.last).to_contain_text("Saved.")
        page.get_by_label("Notes for Data Analyst").fill("Call Dana\non Jan 5")
        page.reload()  # before it was saved
        expect(page.get_by_label("Notes for Data Analyst")).to_have_value("Call Dana\non Jan 5")
        page.get_by_label("Status of Data Analyst").select_option("Interview")
        expect(page.locator(".filters")).to_have_text("All 4Applied 3Interview 1")
        page.get_by_role("button", name="Interview 1").click()
        expect(strips).to_have_count(1)
        page.get_by_role("button", name="All 4").click()
        page.get_by_label("Find").fill("dana")
        expect(strips).to_have_count(1)
        page.get_by_label("Find").fill("")
        page.get_by_role("button", name="Remove Nurse").click()
        expect(strips).to_have_count(3)

        # Somebody else
        other = enter(browser, YOU)
        expect(other.get_by_role("button", name="Mark as applied: SRE at Acme")).to_be_visible()
        other.get_by_role("link", name="Applications").click()
        expect(other.get_by_text("Nothing here yet.")).to_be_visible()
        expect(other.get_by_label("Find")).to_be_hidden()
        browser.close()
    server.shutdown()
    assert problems == []
    saved = load(applications.path_for(store.applications_folder, ME))
    assert [(one.company, one.position, one.status) for one in saved] == [
        ("Globex", "Cloud Engineer", "Applied"),
        ("Acme", "SRE", "Applied"),
        ("Initech", "Data Analyst", "Interview"),
    ]
    assert (saved[-1].day, saved[-1].notes) == ("2026-12-20", "Call Dana\non Jan 5")
    assert abs(date.fromisoformat(saved[0].day) - date.today()) <= timedelta(days=1)
