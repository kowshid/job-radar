"""The commands. Run `python -m jobradar --help` to see them."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import timedelta
from pathlib import Path

from . import adding, clock, config, issues, links, mailer, publish, record, render
from .collect import collect
from .mailer import Mailbox, MailError
from .match import place_matches, title_matches
from .models import SourceError
from .sending import NoReport, send_reports
from .sources import SOURCES
from .store import Store
from .text import count
from .web import Web

LINKS, CONFIG, DATA = Path("links.csv"), Path("config.yml"), Path("data")
PAGE, SITE = Path("page"), Path("site")
SEEN = Path("check.zip")


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jobradar", description="Emails you new jobs from career pages.")
    commands = parser.add_subparsers(required=True, metavar="command")

    def command(name: str, run, about: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=about, description=about)
        sub.set_defaults(run=run)
        return sub

    trying = command("check", check, "Try links and show the jobs on them. The list stays as it is.")
    trying.add_argument("link", nargs="+")
    trying.add_argument("--save", action="store_true", help=f"also save the pages in {SEEN}, to see why one goes wrong")
    command("add", add, "Add links to links.csv. Without a link, paste a list and press Ctrl-D.").add_argument(
        "link", nargs="*"
    )
    command("remove", remove, "Take a company off the list.").add_argument("company", help="its name or its link")
    command("list", show, "Show the companies on the list and how they are doing.")
    command("collect", run_collect, "Read every link and write today's report.").add_argument(
        "--force", action="store_true", help="read again even if today's report exists"
    )
    command("preview", preview, "Write the last report to preview.html, so you can see the email.")
    command("send", send, "Send the reports that are due. Waits up to 15 minutes for midnight UTC.").add_argument(
        "--test", action="store_true", help="only send a short test email, right now"
    )
    command("page", build_page, "Build the web page in the site folder.")
    for name, run, about in (
        ("issues-add", issues_add, "Used by GitHub: add the links from open forms."),
        ("issues-reply", issues_reply, "Used by GitHub: answer the forms and close them."),
    ):
        command(name, run, about).add_argument("results", type=Path)

    options = parser.parse_args(arguments)
    try:
        return options.run(options) or 0
    except (config.ConfigError, MailError, NoReport, SourceError) as error:
        print(error, file=sys.stderr)
        return 1


def check(options: argparse.Namespace) -> int:
    settings = config.load(CONFIG)
    requests = links.parse("\n".join(options.link))

    async def look(request: links.Request, web: Web) -> tuple[adding.Found | None, str]:
        """What the link is read as, with its jobs, and what went wrong."""
        found = adding.Found(request.system, request.board) if request.system else None
        try:
            found = found or await adding.detect(request.url, web)
            if found.jobs is None:
                found.jobs = await SOURCES[found.system].read(found.board or request.url, web)
        except SourceError as error:
            return found, str(error)
        return found, ""

    async def run() -> int:
        failed = 0
        async with Web() as web:
            looking = [asyncio.create_task(look(request, web)) for request in requests]
            for request, task in zip(requests, looking, strict=True):
                print(f"\n{request.url}", flush=True)
                found, problem = await task
                if found:
                    print(f"  Read as:   {SOURCES[found.system].NAME}" + (f" ({found.board})" if found.board else ""))
                if problem:
                    print(f"  Problem:   {problem}")
                    failed += 1
                    continue
                jobs = found.jobs
                newest = max((job.posted for job in jobs if job.posted), default=None)
                wanted = [job for job in jobs if title_matches(job, settings) and place_matches(job, settings)]
                total = getattr(jobs, "total", len(jobs))
                print(f"  Open jobs: {total:,}" + (f", the newest {len(jobs):,} are read" if total > len(jobs) else ""))
                print(f"  Newest:    {newest or 'the list shows no dates'}")
                print(f"  Matching:  {len(wanted):,}")
                for job in (wanted or jobs)[:15]:
                    print(f"    {job.title}{' - ' + job.place if job.place else ''}")
                if len(wanted or jobs) > 15:
                    print(f"    and {len(wanted or jobs) - 15} more")
            if options.save:
                print("\nSaving the pages", flush=True)
                await record.save([request.url for request in requests], web, SEEN)
                print(f"They are in {SEEN.resolve()}")
        return 1 if failed else 0

    return asyncio.run(run())


def add(options: argparse.Namespace) -> int:
    text = "\n".join(options.link) if options.link else sys.stdin.read()

    async def run() -> list[adding.Outcome]:
        known = links.load(LINKS)
        async with Web() as web:
            requests = links.parse(text)
            if len(requests) > 5:
                print(
                    f"Trying {len(requests)} links. Some need a minute, because they are opened in Chrome.\n",
                    flush=True,
                )
            outcomes = await adding.add(
                requests,
                known,
                clock.now().date(),
                web,
                lambda outcome: print(f"{outcome.url}\n  {outcome.message}", flush=True),
            )
        links.save(LINKS, known)
        return outcomes

    outcomes = asyncio.run(run())
    if not outcomes:
        print("I found no links in that.")
    elif len(outcomes) > 5:
        added = sum(outcome.added for outcome in outcomes)
        known = sum(outcome.link is not None and not outcome.added for outcome in outcomes)
        others = [outcome for outcome in outcomes if not outcome.link or (outcome.added and not outcome.readable)]
        print(f"\nAdded {added} of {len(outcomes)} links." + (f" {known} were on the list already." if known else ""))
        if others:
            print("Have a look at these:")
        for outcome in others:
            print(f"  {outcome.url}\n    {outcome.message}")
    return 0 if any(outcome.added for outcome in outcomes) else 1


def remove(options: argparse.Namespace) -> int:
    known = links.load(LINKS)
    wanted = options.company.lower().rstrip("/")
    found = [link for link in known if wanted in (link.company.lower(), link.url.lower().rstrip("/"))]
    if len(found) != 1:
        print(f"{len(found)} companies match that." + (" Use the link instead of the name." if found else ""))
        return 1
    links.save(LINKS, [link for link in known if link is not found[0]])
    print(f"Removed {found[0].company}. Its saved jobs are deleted on the next nightly run.")
    return 0


def show(options: argparse.Namespace) -> int:
    known, status = links.load(LINKS), Store(DATA).load_status()
    for link in known:
        state = status.get(link.id)
        if not state:
            note = "not read yet"
        elif state.problem:
            note = f"could not check: {state.problem}"
        else:
            note = f"{count(state.open_jobs, 'open job')}, last new job {state.last_new or 'not seen yet'}"
        print(f"{link.company[:32]:<33}{link.system:<17}{note}")
    print(f"\n{len(known)} on the list")
    return 0


def run_collect(options: argparse.Namespace) -> int:
    store, day = Store(DATA), clock.report_day(clock.now())
    report = store.load_report(day)
    if report and not options.force:
        print(f"The report for {day} is already there.")
    else:
        settings, known = config.load(CONFIG), links.load(LINKS)
        print(f"Reading {count(len(known), 'link')}. A hundred links take 10 minutes or more.", flush=True)

        async def run() -> dict:
            async with Web() as web:
                result = await collect(known, settings, store, day, web)
                print(f"Read {count(len(known), 'link')} with {count(web.requests.total(), 'request')}.")
                return result

        report = asyncio.run(run())
        summary = render.text(report)
        print(summary)
        _tell_github("GITHUB_STEP_SUMMARY", f"```\n{summary}```\n")

    # Too late for the midnight email? Then GitHub should send it as soon as this run ends.
    late = not report["done"] and clock.now() >= clock.send_time(day) - timedelta(minutes=5)
    _tell_github("GITHUB_OUTPUT", f"late={str(late).lower()}\n")
    return 0


def _tell_github(variable: str, text: str) -> None:
    if path := os.environ.get(variable):
        with open(path, "a", encoding="utf-8") as file:
            file.write(text)


def preview(options: argparse.Namespace) -> int:
    reports = Store(DATA).reports()
    if not reports:
        print("There is no report yet. Run: python -m jobradar collect")
        return 1
    page = Path("preview.html")
    page.write_text(render.html(reports[-1]), encoding="utf-8")
    print(f"Subject: {render.subject(reports[-1])}\nSaved the email as {page.resolve()}")
    return 0


def build_page(options: argparse.Namespace) -> int:
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    publish.build(PAGE, SITE, links.load(LINKS), Store(DATA), config.load(CONFIG).quiet_days, repo)
    print(f"Built the page. To look at it, run this and open http://localhost:8000:\n  python -m http.server -d {SITE}")
    return 0


def send(options: argparse.Namespace) -> int:
    subscribers = mailer.subscribers()
    if "GITHUB_ACTIONS" in os.environ:
        # Everybody can read the log. From here on GitHub shows *** there instead of an address, whatever goes wrong.
        for address in subscribers:
            print(f"::add-mask::{address}", flush=True)
    if options.test:
        with Mailbox.from_environment() as mailbox:
            for address in subscribers:
                mailbox.send(mailbox.test_message(address))
        print(f"Sent a test email to {count(len(subscribers), 'subscriber')}.")
        return 0
    for line in send_reports(Store(DATA), subscribers, Mailbox.from_environment):
        print(line)
    return 0


def issues_add(options: argparse.Namespace) -> int:
    async def run() -> None:
        async with Web() as web:
            await issues.add_from_forms(issues.GitHub(), LINKS, options.results, clock.now().date(), web)

    asyncio.run(run())
    return 0


def issues_reply(options: argparse.Namespace) -> int:
    issues.reply(issues.GitHub(), options.results)
    return 0
