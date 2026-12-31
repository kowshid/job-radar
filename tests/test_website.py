"""The website: who gets in, and what it shows and changes."""

import io
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import date, timedelta

import pytest

from jobradar import cli, config, files, people, website
from jobradar.links import Link
from jobradar.store import Status, Store

DAY = date(2026, 12, 30)
ME, PASSWORD = "me@example.com", "correct horse battery"
FROM_THE_PAGE = {"X-Job-Radar": "1"}
SRE = {"company": "Acme", "title": "SRE", "place": "Troy, MI", "url": "https://acme.com/1"}
NURSE = {"company": "Hospital", "title": "Nurse", "place": "Flint, MI", "url": "https://hospital.com/1"}
REPORT = {
    "day": "2026-12-30",
    "links": 2,
    "problems": [{}],
    "open_jobs": 5,
    "most_per_site": 100,
    "cut": [{"company": "Big", "new": 135, "or_more": False}],
    "jobs": [{**job, "posted": "", "link": "https://acme.com"} for job in (SRE, NURSE)],
}


@pytest.fixture
def store(tmp_path, monkeypatch):
    store = Store(tmp_path)
    people.add(store.private / "users.txt", ME, PASSWORD)
    files.write(store.lists_folder / "michigan.txt", "Acme https://acme.com\nhttps://globex.com/jobs\n")
    files.write(store.lists_folder / "dc.csv", "Agency,https://agency.gov/jobs\n")
    monkeypatch.setattr(website.subprocess, "run", lambda *arguments, **options: None)
    return store


@pytest.fixture
def visitor(store):
    return website.create(store.folder, secure=False).test_client()


@pytest.fixture
def client(visitor):
    log_in(visitor)
    return visitor


def log_in(visitor, email=ME, password=PASSWORD):
    return visitor.post("/login", data={"email": email, "password": password})


def test_nobody_gets_in_without_a_login(visitor):
    assert visitor.get("/").headers["Location"] == "/login"
    paths = ("/api/lists", "/api/lists/michigan", "/api/lists/michigan/file", "/api/titles", "/api/subscribers")
    for path in (*paths, "/api/settings"):
        assert visitor.get(path).status_code == 401
    assert visitor.post("/api/lists", json={"name": "ohio"}, headers=FROM_THE_PAGE).status_code == 401
    assert log_in(visitor, password="wrong password").status_code == 401
    assert log_in(visitor, email="you@example.com").status_code == 401
    assert visitor.get("/api/lists").status_code == 401
    assert "Password" in visitor.get("/login").text
    assert visitor.get(re.search(r"/static/\w+/style.css", visitor.get("/login").text)[0]).status_code == 200
    for path in ("/signup", "/register", "/users"):  # people are added on the server
        assert visitor.get(path).headers["Location"] == "/login"


def test_logging_in_and_out(visitor):
    answer = log_in(visitor, email=" Me@Example.com ")
    assert (answer.status_code, answer.headers["Location"]) == (303, "/")
    cookie = answer.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert "Companies" in visitor.get("/").text
    visitor.post("/logout", headers=FROM_THE_PAGE)
    assert visitor.get("/").status_code == 302


def test_a_new_password_logs_out_everywhere(client, store):
    assert client.get("/api/lists").status_code == 200
    people.add(store.private / "users.txt", ME, "another long password")
    assert client.get("/api/lists").status_code == 401
    log_in(client, password="another long password")
    people.add(store.private / "users.txt", "you@example.com", PASSWORD)
    people.remove(store.private / "users.txt", ME)
    assert client.get("/api/lists").status_code == 401


def test_guessing_passwords_is_stopped(visitor, monkeypatch):
    monkeypatch.setattr(people, "is_right", lambda path, email, password: password == PASSWORD)  # that is much quicker
    for _ in range(website.Tries.MOST):
        assert log_in(visitor, password="guess").status_code == 401
    assert log_in(visitor).status_code == 429
    monkeypatch.setattr(website.Tries, "SECONDS", 0)
    assert log_in(visitor).status_code == 303


def test_the_cookie_only_travels_over_https(store):
    visitor = website.create(store.folder).test_client()
    answer = visitor.post("/login", data={"email": ME, "password": PASSWORD}, headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in answer.headers["Set-Cookie"]


def test_other_websites_can_not_change_anything(client, store):
    assert client.post("/api/lists", json={"name": "ohio"}).status_code == 403
    assert client.delete("/api/lists/michigan").status_code == 403
    assert (store.lists_folder / "michigan.txt").exists()
    rules = client.get("/").headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in rules and "script-src 'self'" in rules


def test_lists_can_be_made_and_deleted(client, store):
    assert client.get("/api/lists").json == {
        "email": ME,
        "lists": [{"id": "dc", "name": "DC"}, {"id": "michigan", "name": "Michigan"}],
    }
    assert client.post("/api/lists", json={"name": "ohio"}, headers=FROM_THE_PAGE).json == {"id": "ohio"}
    answer = client.post("/api/lists", json={"name": "Ohio"}, headers=FROM_THE_PAGE)
    assert (answer.status_code, answer.json) == (400, {"error": "There is already a list called Ohio."})
    client.delete("/api/lists/michigan", headers=FROM_THE_PAGE)
    assert [one["id"] for one in client.get("/api/lists").json["lists"]] == ["dc", "ohio"]
    assert (store.folder / "deleted/michigan.txt").read_text().startswith("Acme")
    assert client.get("/api/lists/michigan").json == {"error": "This list is gone."}
    assert client.get("/api/lists/..%2Fprivate%2Fusers").status_code == 404


def test_companies_can_be_added_and_removed(client, store):
    path = "/api/lists/michigan/companies"
    sent = {
        "text": "Initech https://initech.com\nhttps://acme.com/",
        "file": (io.BytesIO(b"X,https://x.com"), "more.csv"),
    }
    assert client.post(path, data=sent, headers=FROM_THE_PAGE).json == {"added": 2, "known": 1}
    client.delete(path, json={"url": "https://acme.com"}, headers=FROM_THE_PAGE)
    names = [company["name"] for company in client.get("/api/lists/michigan").json["companies"]]
    assert names == ["Globex", "Initech", "X"]
    answer = client.post(path, data={"text": "nothing"}, headers=FROM_THE_PAGE)
    assert answer.status_code == 400 and "I found no links" in answer.json["error"]
    answer = client.get("/api/lists/dc/file")
    assert (answer.data, answer.headers["Content-Disposition"]) == (
        b"Agency,https://agency.gov/jobs\n",
        "attachment; filename=dc.csv",
    )


def test_how_each_company_is_doing(client, store):
    known = [
        ("Broken", Status(problem="the site refused the request (403)")),
        ("Fine", Status(since=DAY, last_ok=DAY, last_new=DAY, open_jobs=1234)),
        ("Quiet", Status(since=DAY - timedelta(40), last_ok=DAY, last_new=DAY - timedelta(15), open_jobs=3)),
        ("Read", Status(open_jobs=12)),
    ]
    links = [Link(f"https://{name}.com", name, "page") for name, _ in known]
    store.remember(links)
    store.save_status({link.id: state for link, (_, state) in zip(links, known, strict=True)})
    text = "".join(f"{link.company} {link.url}\n" for link in [*links, Link("https://added.com", "Added")])
    files.write(store.lists_folder / "michigan.txt", text)
    found = client.get("/api/lists/michigan").json
    assert [(one["name"], one["state"], one["open_jobs"], one["note"]) for one in found["companies"]] == [
        ("Added", "new", None, "Not read yet"),
        ("Broken", "problem", None, "Could not check: the site refused the request (403)"),
        ("Fine", "fine", 1234, ""),
        ("Quiet", "quiet", 3, "No new job for 15 days"),
        ("Read", "new", 12, "New jobs are shown from the next night on"),
    ]


def test_new_companies_are_read_in_the_background(client, store, monkeypatch):
    started = []
    monkeypatch.setattr(website.subprocess, "run", lambda command, **options: started.append(command[1:]))
    for _ in range(3):  # looking again does not start it again
        client.get("/api/lists/michigan")
    client.get("/api/lists/dc")
    for _ in range(100):
        if not client.get("/api/lists/dc").json["looking"]:
            break
    assert started and all(command == ["-m", "jobradar", "look"] for command in started)
    assert len(started) <= 2


def test_the_jobs_of_one_night(client, store):
    store.save_report("michigan", REPORT)
    store.save_report("michigan", {**REPORT, "day": "2026-12-31"})
    assert client.get("/api/lists/michigan").json["nights"] == ["2026-12-31", "2026-12-30"]
    night = client.get("/api/lists/michigan/nights/2026-12-30").json
    assert night == {
        "links": 2,
        "read": 1,
        "open_jobs": 5,
        "most_per_site": 100,
        "cut": ["Big (135)"],
        "sections": ["Software", "DevOps (cloud)", "IT", "Data", "Cyber security"],
        "jobs": [{**SRE, "section": "DevOps (cloud)"}, {**NURSE, "section": ""}],
    }
    assert client.get("/api/lists/michigan/nights/2026-12-29").status_code == 404


def test_job_titles_can_be_added_moved_and_removed(client, store):
    store.save_report("michigan", REPORT)

    def of(answer):
        assert answer.status_code == 200
        return {section["name"]: section["titles"] for section in answer.json["sections"]}

    before = of(client.get("/api/titles"))
    assert list(before) == ["Software", "DevOps (cloud)", "IT", "Data", "Cyber security", ""]
    new = {"section": "IT", "titles": "Nurse, SRE,, help desk "}
    after = of(client.post("/api/titles", json=new, headers=FROM_THE_PAGE))
    assert after["IT"] == [*before["IT"], "Nurse", "SRE", "help desk"]
    assert after["DevOps (cloud)"] == [title for title in before["DevOps (cloud)"] if title != "SRE"]
    night = client.get("/api/lists/michigan/nights/2026-12-30").json  # this sorts the jobs that are there already
    assert [job["section"] for job in night["jobs"]] == ["IT", "IT"]
    after = of(client.delete("/api/titles", json={"section": "IT", "title": "Nurse"}, headers=FROM_THE_PAGE))
    assert after["IT"] == [*before["IT"], "SRE", "help desk"]
    after = of(client.post("/api/titles", json={"section": "", "titles": "sre"}, headers=FROM_THE_PAGE))
    assert (after[""], after["IT"]) == (["sre"], [*before["IT"], "help desk"])
    for wrong in ({"section": "Sales", "titles": "x"}, {"section": "IT", "titles": "!!!"}):
        assert client.post("/api/titles", json=wrong, headers=FROM_THE_PAGE).status_code == 400
    assert of(client.get("/api/titles")) == after


def test_subscribers_can_be_added_and_removed(client, store):
    path = "/api/subscribers"
    assert client.get(path).json == {"subscribers": []}
    client.post(path, json={"email": ME}, headers=FROM_THE_PAGE)
    both = client.post(path, json={"email": "You@example.com"}, headers=FROM_THE_PAGE).json
    assert both == client.get(path).json == {"subscribers": [ME, "you@example.com"]}
    answer = client.post(path, json={"email": "nobody"}, headers=FROM_THE_PAGE)
    assert (answer.status_code, answer.json) == (400, {"error": "This is not an email address: nobody"})
    assert client.delete(path, json={"email": ME}, headers=FROM_THE_PAGE).json == {"subscribers": ["you@example.com"]}
    assert store.subscribers_file.read_text() == "you@example.com\n"


def test_settings(client, store):
    before = client.get("/api/settings").json
    assert before == {"only_us": True, "quiet_days": 15, "most_per_site": 100}
    changed = {**before, "quiet_days": 20}
    assert client.put("/api/settings", json=changed, headers=FROM_THE_PAGE).status_code == 200
    for wrong in ({"quiet_days": None}, {"only_us": "no"}, {"most_per_site": 0}):
        assert client.put("/api/settings", json={**changed, **wrong}, headers=FROM_THE_PAGE).status_code == 400
    assert client.get("/api/settings").json == changed
    assert config.load(store.config_file).sections == config.Config().sections


def test_the_website_ends_itself_without_visitors(monkeypatch):
    ended, busy = threading.Event(), [True]
    monkeypatch.setattr(website.os, "kill", lambda process, signal: ended.set())
    rest = website.Rest(0.2, lambda: busy[0])
    assert not ended.wait(0.5)  # it still reads companies that were just added
    busy[0], rest.last = False, time.monotonic() + 1
    assert not ended.wait(1)  # there was a visitor in between
    assert ended.wait(2)


def test_the_website_stays_small():
    """It only needs the names of the readers for career pages. Loading them would take twice the memory."""
    loaded = "import sys, jobradar.website; print([name for name in sys.modules if name in sys.argv])"
    big = ["httpx", "playwright", "selectolax", "openpyxl", "jobradar.pages", "jobradar.web"]
    run = subprocess.run([sys.executable, "-c", loaded, *big], cwd=website.ROOT, capture_output=True, text=True)
    assert run.stdout == "[]\n", run.stderr


def test_the_user_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBRADAR_DATA", str(tmp_path))
    typed = iter([PASSWORD, PASSWORD, "one password", "another password", "short", "short"])
    monkeypatch.setattr(cli, "getpass", lambda question: next(typed))
    assert cli.main(["user", "Me@example.com"]) == 0
    assert cli.main(["user", ME]) == 1  # the two are not the same
    assert cli.main(["user", ME]) == 1  # too short
    path = tmp_path / "private/users.txt"
    assert people.is_right(path, ME, PASSWORD)
    assert PASSWORD not in path.read_text() and path.stat().st_mode & 0o777 == 0o600
    assert cli.main(["user", "--remove", "you@example.com"]) == 1
    assert cli.main(["user", "--remove", ME]) == 0
    assert not people.is_right(path, ME, PASSWORD)
    said = capsys.readouterr()
    assert "me@example.com can log in now." in said.out.lower()
    assert "at least 10 characters" in said.err


def test_every_address_that_the_pages_use_exists(client):
    """The pages and the program are changed apart from each other, so this keeps them together."""
    scripts = [path.read_text() for path in (website.ROOT / "page/static/js").glob("*.js")]
    used = {re.sub(r"\$\{[^}]*\}", "x", path) for text in scripts for path in re.findall(r"/api/[\w/${}().]*", text)}
    rules = [re.sub(r"<\w+>", "x", str(rule)) for rule in client.application.url_map.iter_rules()]
    assert used and used <= set(rules) | {f"{rule}/" for rule in rules}
    files_used = re.findall(r'"(/static/[^"]+)"', client.get("/").text + client.get("/login").text)
    assert len(files_used) == 7
    for path in files_used:
        assert client.get(path).status_code == 200


def test_an_update_gives_the_files_new_addresses(client, tmp_path):
    """Browsers keep the files of the pages for a year, and the pages themselves not at all."""
    assert client.get("/").headers["Cache-Control"] == "no-store"
    script = re.search(r"/static/(\w+)/js/app.js", client.get("/").text)
    assert "max-age=31536000" in client.get(script[0]).headers["Cache-Control"]
    assert client.get("/api/lists/michigan/file").headers["Cache-Control"] == "no-store"
    shutil.copytree(website.ROOT / "page/static", tmp_path / "static")
    assert website._version(tmp_path / "static") == script[1]
    (tmp_path / "static/js/dom.js").write_text("changed")
    assert website._version(tmp_path / "static") != script[1]


def test_the_pages_in_a_browser(store):
    """One round through everything, the way a person does it."""
    from playwright.sync_api import Error, expect, sync_playwright
    from werkzeug.serving import make_server

    store.save_report("michigan", REPORT)
    server = make_server("127.0.0.1", 0, website.create(store.folder, secure=False), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    problems = []
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", chromium_sandbox=False)
        except Error:
            pytest.skip("there is no Chrome here")
        page = browser.new_page(base_url=f"http://127.0.0.1:{server.server_port}")
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())

        page.goto("/")
        page.get_by_label("Email").fill(ME)
        page.get_by_label("Password").fill(PASSWORD)
        page.get_by_role("button", name="Log in").click()

        page.get_by_role("link", name="Michigan").click()
        expect(page.locator("h2")).to_have_text(["DevOps (cloud) 1", "Other new jobs 1"])
        expect(page.locator(".jobs .match")).to_have_text(re.compile("SRE.*Acme.*Troy, MI"))
        expect(page.get_by_text("There were more at Big (135)")).to_be_visible()
        page.get_by_role("button", name="Other 1").click()
        expect(page.locator("h2")).to_have_text(["Other new jobs 1"])

        page.get_by_role("link", name="Job titles").click()
        page.get_by_label("Add to IT").fill("nurse, SRE")
        page.keyboard.press("Enter")
        expect(page.get_by_text("Moved here from DevOps (cloud).")).to_be_visible()
        page.get_by_role("button", name="Remove SRE").click()
        expect(page.get_by_role("button", name="Remove SRE")).to_have_count(0)
        page.get_by_role("link", name="New jobs").click()
        expect(page.locator("h2")).to_have_text(["IT 1", "Other new jobs 1"])

        page.get_by_role("button", name="New list").click()
        page.get_by_label("Name of the list").fill("ohio")
        page.get_by_role("button", name="Make the list").click()
        expect(page.locator(".lists [aria-current]")).to_have_text("Ohio")
        page.get_by_label("Links").fill("Initech https://initech.com\nhttps://hooli.com/careers")
        page.get_by_role("button", name="Add", exact=True).click()
        expect(page.get_by_text("Added 2 companies.")).to_be_visible()
        page.get_by_role("button", name="Remove Initech").click()
        expect(page.locator("tbody th")).to_have_text(["Hooli"])

        page.get_by_role("link", name="Settings").click()
        expect(page.get_by_text("Nobody gets the emails yet.")).to_be_visible()
        for address in (ME, "you@example.com", ME):
            page.get_by_label("Add an email address").fill(address)
            page.get_by_role("button", name="Add").click()
        expect(page.get_by_text(f"{ME} gets the emails already.")).to_be_visible()
        page.get_by_role("button", name="Remove you@example.com").click()
        expect(page.locator(".strips li")).to_have_text([f"{ME}Remove"])
        page.get_by_label("Days until a company is quiet").fill("20")
        page.get_by_role("button", name="Save").click()
        expect(page.get_by_text("Saved.")).to_be_visible()

        page.get_by_role("link", name="Companies").click()
        page.get_by_role("button", name="Delete this list").click()
        expect(page.locator(".lists a")).to_have_text(["DC", "Michigan"])
        page.get_by_role("button", name="Log out").click()
        expect(page.get_by_label("Password")).to_be_visible()
        browser.close()
    server.shutdown()
    assert problems == []
    assert store.subscribers_file.read_text() == f"{ME}\n"
    settings = config.load(store.config_file)
    assert (settings.quiet_days, settings.sections["IT"][-1]) == (20, "nurse")
