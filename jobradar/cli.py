"""The commands. Run `./radar --help` to see them."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from dataclasses import asdict
from getpass import getpass
from pathlib import Path

from . import applications, clock, config, files, links, lists, mailer, people, record, render
from .collect import collect, look
from .job_page import Found, look_up
from .mailer import Mailbox, MailError
from .match import section_of
from .models import SourceError
from .places import in_the_us
from .reading import read_link
from .sending import NoReport, send_reports
from .sources import SOURCES, UNKNOWN
from .store import Status, Store
from .text import count
from .web import Web

SEEN = Path("check.zip")
ERRORS = (config.ConfigError, lists.ListError, MailError, NoReport, people.PeopleError, SourceError)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="./radar", description="Emails you new jobs from career pages.")
    parser.set_defaults(store=Store(Path(os.environ.get("JOBRADAR_DATA", "data"))))
    commands = parser.add_subparsers(required=True, metavar="command")

    def command(name: str, run, about: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=about, description=about)
        sub.set_defaults(run=run)
        return sub

    trying = command("check", check, "Try links and show the jobs on them. No list changes.")
    trying.add_argument("link", nargs="+")
    trying.add_argument("--save", action="store_true", help=f"also save the pages in {SEEN}, to see why one goes wrong")

    adding = command("add", add, "Add companies to a list. Without a link, paste them and press Ctrl-D.")
    adding.add_argument("link", nargs="*")
    adding.add_argument("--list", required=True, metavar="NAME", help="for example michigan")
    removing = command("remove", remove, "Take a company off a list.")
    removing.add_argument("company", nargs="+", help="its name or its link")
    removing.add_argument("--list", required=True, metavar="NAME")
    command("list", show, "Show the companies on every list and how they are doing.")

    command("look", run_look, "Read the links that were never read before.")
    command("job", show_job, "Show the company and the position behind the link of one job.").add_argument("link")
    command("collect", run_collect, "Read every link and write today's reports.").add_argument(
        "--force", action="store_true", help="read again even if today's reports exist"
    )
    command(
        "preview", preview, "Write the last report of a list to preview.html, so you can see the email."
    ).add_argument("--list", metavar="NAME", default="")
    command("send", send, "Send the emails that are due.").add_argument(
        "--test", action="store_true", help="only send a short test email to every subscriber"
    )

    command("gmail", gmail, "Save the Gmail account that sends the emails, and try it.")
    login = command("user", user, "Let somebody log in on the website, or give them a new password.")
    login.add_argument("email")
    login.add_argument("--remove", action="store_true", help="take the login away")
    command("serve", serve, "Show the website on this computer, to try it.").add_argument(
        "--port", type=int, default=7152
    )

    options = parser.parse_args(arguments)
    try:
        return options.run(options) or 0
    except ERRORS as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # Ctrl-C
        logging.disable()  # it stops Chrome too, and whatever still waits for it would complain
        print("\nStopped.", file=sys.stderr)
        return 130


# Links and lists


def check(options: argparse.Namespace) -> int:
    settings = config.load(options.store.config_file)
    requests = links.parse("\n".join(options.link))

    async def read(link: links.Link, web: Web):
        """The jobs on it, or what went wrong."""
        try:
            return await read_link(link, web), ""
        except SourceError as error:
            return [], str(error)

    async def run() -> int:
        failed = 0
        async with Web(only_us=settings.only_us) as web:
            asked = [links.Link(one.url, one.company, one.system or UNKNOWN, one.board) for one in requests]
            reading = [asyncio.create_task(read(link, web)) for link in asked]
            for link, task in zip(asked, reading, strict=True):
                print(f"\n{link.url}", flush=True)
                jobs, problem = await task
                if link.system != UNKNOWN:
                    print(f"  Read as:   {SOURCES[link.system].NAME}" + (f" ({link.board})" if link.board else ""))
                if problem:
                    print(f"  Problem:   {problem}")
                    failed += 1
                    continue
                total, here = getattr(jobs, "total", len(jobs)), in_the_us(jobs) if settings.only_us else jobs
                newest = max((job.posted for job in here if job.posted), default=None)
                sections = {job.id: section_of(job.title, settings) for job in here}
                wanted = [job for job in here if sections[job.id]]
                print(f"  Open jobs: {total:,}" + (f", the newest {len(jobs):,} are read" if total > len(jobs) else ""))
                if len(here) < len(jobs):
                    print(f"  Abroad:    {len(jobs) - len(here):,}, and these are left out")
                print(f"  Newest:    {newest or 'the list shows no dates'}")
                print(f"  Matching:  {len(wanted):,}")
                for job in (wanted or here)[:15]:
                    section = f"{sections[job.id]}: " if sections[job.id] else ""
                    print(f"    {section}{job.title}{' - ' + job.place if job.place else ''}")
                if len(wanted or here) > 15:
                    print(f"    and {len(wanted or here) - 15} more")
            if options.save:
                print("\nSaving the pages", flush=True)
                await record.save([link.url for link in asked], web, SEEN)
                print(f"They are in {SEEN.resolve()}")
        return 1 if failed else 0

    return asyncio.run(run())


def add(options: argparse.Namespace) -> int:
    requests = links.parse("\n".join(options.link) if options.link else sys.stdin.read())
    if not requests:
        print("I found no links in that.")
        return 1
    folder = options.store.lists_folder
    with files.alone(folder):
        try:
            name = _list(options)
        except lists.ListError:
            name = lists.create(folder, options.list)
        new = lists.add(folder, name, requests)
    known = len(requests) - len(new)
    print(f"Added {len(new)} to {lists.title(name)}." + (f" {known} were on it already." if known else ""), flush=True)
    return run_look(options) if new else 0


def _list(options: argparse.Namespace) -> str:
    """The name of the list that somebody typed, however they wrote it."""
    names = lists.names(options.store.lists_folder)
    if same := [name for name in names if lists.title(name).casefold() == lists.title(options.list).casefold()]:
        return same[0]
    there = ", ".join(names) or "none yet"
    raise lists.ListError(f"There is no list called {options.list}. These are there: {there}.")


def remove(options: argparse.Namespace) -> int:
    name, wanted = _list(options), " ".join(options.company).strip()
    on_list = options.store.links(name)
    found = [
        link
        for link in on_list
        if wanted.casefold() == link.name.casefold() or links.key(wanted) == links.key(link.url)
    ]
    if len(found) != 1:
        if found:
            print(f"{len(found)} companies on {lists.title(name)} have this name. Use the link instead.")
        else:
            similar = [link.name for link in on_list if wanted.casefold() in link.name.casefold()][:5]
            hint = f" Do you mean {' or '.join(similar)}?" if similar else ""
            print(f"No company on {lists.title(name)} has this name or link.{hint}")
        return 1
    with files.alone(options.store.lists_folder):
        lists.remove(options.store.lists_folder, name, found[0].url)
    print(f"Removed {found[0].name} from {lists.title(name)}.")
    return 0


def show(options: argparse.Namespace) -> int:
    status = options.store.load_status()
    for name, on_list in options.store.all_links().items():
        print(f"{lists.title(name)}, {len(on_list)} companies")
        for link in on_list:
            print(f"  {link.name[:32]:<33}{link.system:<17}{_note(status.get(link.id))}")
    return 0


def _note(state: Status | None) -> str:
    if not state:
        return "not read yet"
    if state.problem:
        return f"could not check: {state.problem}"
    return f"{count(state.open_jobs or 0, 'open job')}, last new job {state.last_new or 'not seen yet'}"


# The nightly run


def show_job(options: argparse.Namespace) -> int:
    """The website runs this too. It stays small because it doesn't read pages itself."""

    async def run() -> Found:
        async with Web() as web:
            return await look_up(options.link, options.store, web)

    print(json.dumps(asdict(asyncio.run(run())), ensure_ascii=False))
    return 0


def _only_run(store: Store):
    return files.alone(store.folder, "reading", "Career pages are being read right now. Waiting until that is done.")


def run_look(options: argparse.Namespace) -> int:
    store, settings = options.store, config.load(options.store.config_file)

    def tell(link: links.Link, state: Status) -> None:
        how = SOURCES[link.system].NAME if link.system in SOURCES else "unknown"
        said = f"could not check: {state.problem}" if state.problem else count(state.open_jobs or 0, "open job")
        print(f"{link.name} ({how}): {said}", flush=True)

    async def run() -> None:
        async with Web(only_us=settings.only_us) as web:
            await look(store.all_links(), settings, store, web, tell)

    with _only_run(store):
        asyncio.run(run())
    return 0


def run_collect(options: argparse.Namespace) -> int:
    store, day = options.store, clock.report_day(clock.now())
    with _only_run(store):
        all_links = {name: on_list for name, on_list in store.all_links().items() if on_list}
        if not all_links:
            print("There are no companies yet. Add some on the website.")
            return 0
        if all(store.load_report(name, day) for name in all_links) and not options.force:
            print(f"The reports for {day} are already there.")
        else:
            settings = config.load(store.config_file)
            number = len({links.key(link.url) for on_list in all_links.values() for link in on_list})
            print(f"Reading {count(number, 'link')}. A hundred links take 10 minutes or more.", flush=True)

            async def run() -> dict[str, dict]:
                async with Web(only_us=settings.only_us) as web:
                    reports = await collect(all_links, settings, store, day, web)
                    print(f"Read {count(number, 'link')} with {count(web.requests.total(), 'request')}.")
                    return reports

            for report in asyncio.run(run()).values():
                print(f"\n{render.text(report, settings)}")
    if clock.now() >= clock.send_time(day):  # this is a late run, so the emails don't have to wait
        return send(argparse.Namespace(store=store, test=False))
    return 0


def preview(options: argparse.Namespace) -> int:
    name = _list(options) if options.list else next(iter(lists.names(options.store.lists_folder)), "")
    nights = options.store.nights(name)
    if not nights:
        print("There is no report yet. Run: ./radar collect")
        return 1
    report, page = options.store.load_report(name, nights[-1]), Path("preview.html")
    settings = config.load(options.store.config_file)
    page.write_text(render.html(report, settings), encoding="utf-8")
    print(f"Subject: {render.subject(report, settings)}\nSaved the email as {page.resolve()}")
    return 0


def send(options: argparse.Namespace) -> int:
    store, account = options.store, options.store.private / "gmail.txt"
    subscribers = mailer.subscribers(store.subscribers_file)
    if options.test:
        with Mailbox.from_file(account) as mailbox:
            for address in subscribers:
                mailbox.send(mailbox.test_message(address))
        print(f"Sent a test email to {count(len(subscribers), 'subscriber')}.")
        return 0
    with _only_run(store):  # wait until the nightly run is done
        for line in send_reports(store, subscribers, lambda: Mailbox.from_file(account)):
            print(line)
    return 0


# The server


def gmail(options: argparse.Namespace) -> int:
    address = input("Gmail address: ").strip()
    password = getpass("App password (you don't see it while you type): ")
    with Mailbox(address, "".join(password.split())) as mailbox:
        mailbox.send(mailbox.test_message(address))
    files.write(options.store.private / "gmail.txt", f"{address}\n{password}\n", private=True)
    print(f"It works. There is a test email in the inbox of {address}.")
    return 0


def user(options: argparse.Namespace) -> int:
    path = options.store.private / "users.txt"
    if options.remove:
        people.remove(path, options.email)
        print(f"{options.email} can't log in any more.")
        if (kept := applications.path_for(options.store.applications_folder, options.email.strip().lower())).exists():
            print(f"The applications are still in {kept}. Delete this file if nobody needs it.")
        return 0
    password = getpass("Password (you don't see it while you type): ")
    if password != getpass("The same password again: "):
        raise people.PeopleError("The two passwords are not the same. Nothing changed.")
    people.add(path, options.email, password)
    print(f"{options.email} can log in now.")
    return 0


def serve(options: argparse.Namespace) -> int:
    from .website import create  # only here, because the nightly run doesn't need it

    print(f"Open http://localhost:{options.port} and press Ctrl-C to stop.", flush=True)
    create(options.store.folder, secure=False).run(port=options.port, threaded=True)
    return 0
