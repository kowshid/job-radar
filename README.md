# Job Radar

Every night, Job Radar reads a list of career pages and sends an email with the jobs that went live
that day. It runs on free services only.

**[See last night's jobs](https://kowshid.github.io/job-radar/)**

![The web page, here with made-up companies](.github/page.png)

## What it does

- It finds a new job anywhere on a career page, not only on the first page of the list.
- The email arrives at 00:00 UTC. Jobs with a title you look for are at the top. All others are
  counted for each company and listed in the attached file.
- It says which companies had no new job for 7 days, and which pages could not be read.
- Companies are added and removed with a form on GitHub or in the terminal.

## How it works

```mermaid
flowchart LR
    timer["Cloudflare Worker<br>keeps the time"] -- 23:00 UTC --> collect["Collect jobs<br>GitHub Actions"]
    pages["Career pages"] --> collect
    collect --> data["data/<br>in this repo"]
    data --> site["Web page<br>GitHub Pages"]
    data --> send["Send email<br>GitHub Actions"]
    timer -- 23:57 UTC --> send
```

Everything it remembers is plain text in `data/`, so each night is one commit that shows what
changed. There is no database and no server.

## What made it interesting

**Reading any career page.** There are 20 readers for hiring systems, such as Workday, Greenhouse,
Lever, Oracle, ADP and UKG. They ask the system for its list of jobs. All other pages are read the
way a person reads them: `pages.py` looks for lines that sound like a job title, and for the place,
the day and the link that belong to them. Pages that draw their jobs with a script are opened in
Chrome. When the link to page 2 of a list is broken, the map that the site makes for search engines
still has the other jobs.

**Knowing what is new.** Many sites hide the day a job went live. So Job Radar remembers every job
it has seen, and a job is new when it was never there before. A job that disappears and comes back
within 30 days is not new. Neither are old jobs that move up when others are taken down.

**Midnight means midnight.** GitHub can start scheduled runs hours late. A small Cloudflare Worker
starts them on time instead, and GitHub's own schedule is the backup. Every step can run twice, and
still nobody gets the same email twice.

**Being a good guest.** Each site gets a few requests at a time, once a day. When a site is busy,
Job Radar waits. It says openly that it is a program, and when a site refuses it, it doesn't try to
get around that.

**Private parts in a public repo.** The email addresses are GitHub secrets. The saved reports and
the run logs only say "subscriber 2".

**Tests without a network.** They play night after night against pretend career sites that copy the
odd habits of the real ones.

## Run your own

[SETUP.md](SETUP.md) has every step, from an empty folder to the first email.

## What is where

| Path | What it does |
| --- | --- |
| `links.csv`, `config.yml` | The companies on the list, and the job titles and places to look for |
| `jobradar/sources/` | One reader for each hiring system |
| `jobradar/pages.py`, `titles.py`, `chrome.py`, `sitemap.py` | Reading all other web pages |
| `jobradar/collect.py`, `store.py` | The nightly run, and what it remembers |
| `jobradar/render.py`, `mailer.py`, `sending.py` | The email |
| `jobradar/adding.py`, `issues.py` | Adding and removing companies |
| `jobradar/publish.py`, `page/` | The web page |
| `data/` | Every job seen, how each company is doing, and 30 days of reports |
| `.github/workflows/` | The runs on GitHub |
| `timer/` | The Cloudflare Worker |
| `tests/` | The tests |
