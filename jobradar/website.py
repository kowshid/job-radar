"""The website: the new jobs, the applications, the lists of companies and the settings, for people who are logged in.

Everything it shows and changes is in the data folder. The pages are in the page folder, and they
get what they show from the addresses below that start with /api/.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import applications, config, files, lists, mailer, match, people
from .links import Link, key, parse
from .render import cut_at
from .store import Status, Store
from .text import count

ROOT = Path(__file__).parent.parent
RULES = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; "
    "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)


def create(data: str | Path = "", secure: bool = True, rest_after: float = 0) -> Flask:
    """`secure` is False only on your own computer, where the address starts with http.

    After `rest_after` seconds without visitors, the website ends itself. See Rest.
    """
    store = Store(Path(data or os.environ.get("JOBRADAR_DATA", ROOT / "data")))
    users, tries, looking = store.private / "users.txt", Tries(), Looking(store)
    rest = Rest(rest_after, lambda: looking.now or tries.remembers())

    static = ROOT / "page" / "static"
    app = Flask(
        __name__, template_folder=ROOT / "page", static_folder=static, static_url_path=f"/static/{_version(static)}"
    )
    app.secret_key = _session_key(store.private / "session-key.txt")
    app.config.update(
        SESSION_COOKIE_NAME="job_radar",
        SESSION_COOKIE_SECURE=secure,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        MAX_CONTENT_LENGTH=2_000_000,
        SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=365),
    )
    if secure:  # nginx is in front, and says who is asking
        app.wsgi_app = ProxyFix(app.wsgi_app)

    # Who may do what

    @app.before_request
    def stay_awake():
        rest.last = time.monotonic()

    @app.before_request
    def only_for_people_who_are_logged_in():
        if request.endpoint in ("login", "static"):
            return None
        scrambled = people.load(users).get(session.get("email", ""))
        if scrambled and session.get("mark") == _mark(scrambled):
            return None
        session.clear()
        if request.path.startswith("/api/"):
            abort(401, "Please log in again.")
        return redirect(url_for("login"))

    @app.before_request
    def only_from_its_own_pages():
        """Other websites can't send this header, so they can't change anything in your name."""
        only_looks = request.method in ("GET", "HEAD") or request.endpoint == "login"
        if not only_looks and request.headers.get("X-Job-Radar") != "1":
            abort(403, "This only works on the website itself.")

    @app.after_request
    def protect(response):
        response.headers["Content-Security-Policy"] = RULES
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def refuse(error: HTTPException):
        return jsonify(error=error.description), error.code

    @app.errorhandler(applications.ApplicationError)
    @app.errorhandler(lists.ListError)
    @app.errorhandler(config.ConfigError)
    @app.errorhandler(mailer.MailError)
    def explain(error: Exception):
        return jsonify(error=str(error)), 400

    # Pages

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render_template("login.html", problem="", email="")
        email, password = request.form.get("email", "").strip().lower(), request.form.get("password", "")
        if tries.too_many(email, request.remote_addr):
            return render_template("login.html", problem="Too many tries. Wait 15 minutes.", email=email), 429
        if not people.is_right(users, email, password):
            tries.failed(email, request.remote_addr)
            return render_template("login.html", problem="The email or the password is wrong.", email=email), 401
        session.clear()
        session.permanent = True
        session["email"], session["mark"] = email, _mark(people.load(users)[email])
        return redirect(url_for("home"), 303)

    @app.post("/logout")
    def logout():
        session.clear()
        return jsonify()

    @app.get("/")
    def home():
        return render_template("index.html")

    # Lists

    def existing(name: str) -> str:
        if name not in lists.names(store.lists_folder):
            abort(404, "This list is gone.")
        return name

    @app.get("/api/lists")
    def all_lists():
        names = lists.names(store.lists_folder)
        return jsonify(email=session["email"], lists=[{"id": name, "name": lists.title(name)} for name in names])

    @app.post("/api/lists")
    def new_list():
        with files.alone(store.lists_folder):
            return jsonify(id=lists.create(store.lists_folder, request.get_json().get("name", "")))

    @app.get("/api/lists/<name>")
    def one_list(name: str):
        links, status = store.links(existing(name)), store.load_status()
        looking.start([link for link in links if link.id not in status])
        quiet_days = config.load(store.config_file).quiet_days
        companies = [_company(link, status.get(link.id), quiet_days) for link in links]
        companies.sort(key=lambda company: company["name"].lower())
        return jsonify(companies=companies, nights=store.nights(name)[::-1], looking=looking.now)

    @app.delete("/api/lists/<name>")
    def delete_list(name: str):
        with files.alone(store.lists_folder):
            lists.delete(store.lists_folder, existing(name), store.folder / "deleted")
        return jsonify()

    @app.get("/api/lists/<name>/file")
    def download(name: str):
        path = lists.files_of(store.lists_folder, existing(name))[0]
        return send_file(io.BytesIO(path.read_bytes()), as_attachment=True, download_name=path.name)

    @app.get("/api/lists/<name>/nights/<day>")
    def night(name: str, day: str):
        if day not in store.nights(existing(name)):
            abort(404, "There is nothing for this night.")
        applied = {applications.job_key(one.link) for one in applications.load(mine())}
        return jsonify(_night(store.load_report(name, day), config.load(store.config_file), applied))

    @app.post("/api/lists/<name>/companies")
    def add_companies(name: str):
        requests = parse(request.form.get("text", ""))
        if (sent := request.files.get("file")) and sent.filename:
            requests += lists.from_file(sent.filename, sent.read())
        if not requests:
            raise lists.ListError("I found no links in that. Write one on each line, such as https://acme.com/careers")
        with files.alone(store.lists_folder):
            new = lists.add(store.lists_folder, existing(name), requests)
        return jsonify(added=len(new), known=len({key(one.url) for one in requests}) - len(new))

    @app.delete("/api/lists/<name>/companies")
    def remove_company(name: str):
        with files.alone(store.lists_folder):
            lists.remove(store.lists_folder, existing(name), request.get_json().get("url", ""))
        return jsonify()

    # Applications. Everybody only gets their own.

    def mine() -> Path:
        return applications.path_for(store.applications_folder, session["email"])

    @app.get("/api/applications")
    def all_applications():
        return jsonify(statuses=applications.STATUSES, applications=applications.load(mine()))

    @app.post("/api/applications")
    def add_application():
        data = request.get_json()
        parts = {name: data.get(name, "") for name in ("link", "day", "company", "position")}
        return jsonify(applications.add(mine(), **parts))

    @app.patch("/api/applications")
    def change_application():
        data = request.get_json()
        parts = {name: data[name] for name in ("day", "company", "position", "status", "notes") if name in data}
        return jsonify(applications.change(mine(), data.get("link", ""), **parts))

    @app.delete("/api/applications")
    def remove_application():
        applications.remove(mine(), request.get_json().get("link", ""))
        return jsonify()

    @app.post("/api/applications/look")
    def look_up_application():
        """For somebody who only typed the link: read the company and the position from the page of the job."""
        there = applications.get(mine(), request.get_json().get("link", ""))
        found = _look_up(store, there.link)
        problem = found.pop("problem")
        return jsonify(application=applications.fill_in(mine(), there.link, found), problem=problem)

    # Job titles

    @app.get("/api/titles")
    def titles():
        return jsonify(_titles(config.load(store.config_file)))

    @app.post("/api/titles")
    def add_titles():
        data = request.get_json()
        with config.changing(store.config_file) as settings:
            match.add_titles(config.split(data["titles"]), data["section"], settings)
        return jsonify(_titles(settings))

    @app.delete("/api/titles")
    def remove_title():
        data = request.get_json()
        with config.changing(store.config_file) as settings:
            match.remove_title(data["title"], data["section"], settings)
        return jsonify(_titles(settings))

    # Settings

    @app.get("/api/settings")
    def settings():
        now = config.load(store.config_file)
        return jsonify({name: getattr(now, name) for name in config.RULES})

    @app.put("/api/settings")
    def save_settings():
        with config.changing(store.config_file) as settings:
            config.set_rules(settings, request.get_json())
        return jsonify()

    @app.get("/api/subscribers")
    def subscribers():
        return jsonify(subscribers=files.lines(store.subscribers_file))

    @app.post("/api/subscribers")
    def add_subscriber():
        return jsonify(subscribers=mailer.subscribe(store.subscribers_file, request.get_json()["email"]))

    @app.delete("/api/subscribers")
    def remove_subscriber():
        return jsonify(subscribers=mailer.unsubscribe(store.subscribers_file, request.get_json()["email"]))

    return app


class Tries:
    """Stops somebody who is guessing passwords."""

    MOST, SECONDS = 10, 15 * 60

    def __init__(self) -> None:
        self._failed: list[tuple[float, str | None]] = []

    def remembers(self) -> bool:
        self._failed = [(when, one) for when, one in self._failed if when > time.monotonic() - self.SECONDS]
        return bool(self._failed)

    def too_many(self, *who: str | None) -> bool:
        return self.remembers() and any(sum(one == name for _, one in self._failed) >= self.MOST for name in who)

    def failed(self, *who: str | None) -> None:
        self._failed += [(time.monotonic(), name) for name in who]


class Looking:
    """Reads links that were just added. It does that in a program of its own, so the website stays small."""

    def __init__(self, store: Store):
        self._store = store
        self._lock = threading.Lock()
        self._asked: set[str] = set()  # each link only once, or a problem could start it again and again
        self._wanted = False
        self.now = False

    def start(self, links: list[Link]) -> None:
        with self._lock:
            new = {key(link.url) for link in links} - self._asked
            self._asked |= new
            self._wanted = self._wanted or bool(new)
            if self._wanted and not self.now:
                self.now = True
                threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            with self._lock:
                self.now = self._wanted
                self._wanted = False
                if not self.now:
                    return
            _run(self._store, "look", stdout=subprocess.DEVNULL)


def _look_up(store: Store, link: str) -> dict[str, str]:
    """The company and the position of one job, and what went wrong. See job_page.py."""
    try:
        return json.loads(_run(store, "job", link, stdout=subprocess.PIPE, timeout=30).stdout)
    except subprocess.TimeoutExpired:
        return {"problem": "the site took too long to answer"}
    except ValueError:
        return {"problem": "the page could not be read"}


def _run(store: Store, *words: str, **options) -> subprocess.CompletedProcess:
    """Run a command of Job Radar, such as "look"."""
    env = {**os.environ, "JOBRADAR_DATA": str(store.folder.resolve())}
    return subprocess.run([sys.executable, "-m", "jobradar", *words], cwd=ROOT, env=env, **options)


class Rest:
    """Ends the website after some time without visitors, so that it takes no memory then.

    systemd still listens, and starts it again for the next visitor. See deploy/job-radar.socket.
    """

    def __init__(self, seconds: float, busy: Callable[[], bool]):
        self.last = time.monotonic()
        self._seconds, self._busy = seconds, busy
        if seconds:
            threading.Thread(target=self._wait, daemon=True).start()

    def _wait(self) -> None:
        while (left := self.last + self._seconds - time.monotonic()) > 0 or self._busy():
            time.sleep(max(left, 1))
        os.kill(os.getppid(), signal.SIGTERM)  # this runs in a worker of gunicorn, and that is gunicorn itself


def _company(link: Link, state: Status | None, quiet_days: int) -> dict:
    """The same rules as in the email, so both always agree."""
    if not state:
        kind, note = "new", "Not read yet"
    elif state.problem:
        kind, note = "problem", f"Could not check: {state.problem}"
    elif not state.last_ok:
        kind, note = "new", "New jobs are shown from the next night on"
    elif state.silent() >= quiet_days:
        kind, note = "quiet", f"No new job for {count(state.silent(), 'day')}"
    else:
        kind, note = "fine", ""
    return {
        "name": link.name,
        "url": link.url,
        "open_jobs": state.open_jobs if state else None,
        "last_new": state.last_new.isoformat() if state and state.last_new else "",
        "state": kind,
        "note": note,
    }


def _titles(settings: config.Config) -> dict:
    """The titles of each section, and at the end the ones that keep a job out of all sections."""
    named = [{"name": name, "titles": titles} for name, titles in settings.sections.items()]
    return {"sections": [*named, {"name": "", "titles": settings.never}]}


def _night(report: dict, settings: config.Config, applied: set[str]) -> dict:
    """The jobs go into sections with the settings of now, so a new title also sorts the jobs of the last nights."""
    parts = ("company", "title", "place", "url")
    return {
        "links": report["links"],
        "read": report["links"] - len(report["problems"]),
        "open_jobs": report["open_jobs"],
        "most_per_site": report["most_per_site"],
        "cut": [f"{item['company']} ({cut_at(item)})" for item in report["cut"]],
        "sections": list(settings.sections),
        "jobs": [
            {
                **{part: job[part] for part in parts},
                "section": match.section_of(job["title"], settings),
                "applied": applications.job_key(job["url"]) in applied,
            }
            for job in report["jobs"]
        ],
    }


def _version(folder: Path) -> str:
    """Changes with the files in this folder. It is a part of their addresses, because browsers and Cloudflare keep
    these files, and would mix old ones with new ones after an update."""
    whole = hashlib.sha256()
    for path in sorted(folder.rglob("*.*")):
        whole.update(path.read_bytes())
    return whole.hexdigest()[:10]


def _mark(scrambled: str) -> str:
    """Changes with the password, so a new password logs out everywhere."""
    return hashlib.sha256(scrambled.encode()).hexdigest()[:16]


def _session_key(path: Path) -> str:
    if not path.exists():
        files.write(path, secrets.token_hex(32), private=True)
    return path.read_text(encoding="utf-8")
