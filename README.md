# Job Radar

Every night, Job Radar reads the career pages of the companies on your lists and sends an email with
the jobs that went live that day. You can have a list for each state, and each list has its own email.
A small website shows the new jobs and changes the lists.

![The website, here with made-up companies](.github/website.png)

## What it does

- It finds a new job anywhere on a career page, not only on the first page of the list.
- The emails arrive at 06:00 UTC, which is around midnight in the US. Jobs with a title you look for
  are at the top. All others are counted for each company and listed in the attached file.
- Jobs in other countries are left out. Jobs that don't say where they are stay in.
- It says which companies had no new job for 15 days, and which pages could not be read.
- The website is only for people with a login. They can see the new jobs, add and remove companies and
  lists, and change the titles to look for and who gets the email.
- There is no database. Everything is in one folder, in files that you can open: a list is a text,
  CSV or Excel file with one company on each line.

## How it works

```mermaid
flowchart LR
    pages["Career pages"] -- 05:00 UTC --> collect["Collect jobs"]
    lists["Your lists<br>.txt .csv .xlsx"] --> collect
    collect --> data["What it remembers<br>plain files"]
    data -- 06:00 UTC --> send["Send emails<br>one for each list"]
    data --> website["Website<br>nginx, gunicorn, Flask"]
    website --> lists
```

It runs on one server with Ubuntu, next to other websites. systemd starts the nightly runs.

## What made it interesting

**Reading any career page.** There are 21 readers for hiring systems, such as Workday, Greenhouse,
Lever, Oracle, ADP and UKG. They ask the system for its list of jobs. All other pages are read the
way a person reads them: `pages.py` looks for lines that sound like a job title, and for the place,
the day and the link that belong to them. Pages that draw their jobs with a script are opened in
Chrome. When the link to page 2 of a list is broken, the map that the site makes for search engines
still has the other jobs.

**Knowing what is new.** Many sites hide the day a job went live. So Job Radar remembers every job
it has seen, and a job is new when it was never there before. A job that disappears and comes back
within 30 days is not new. Neither are old jobs that move up when others are taken down.

**Files instead of a database.** The website, the nightly run and a person with a text editor can all
change the same files. Every change is written to a new file that then takes the place of the old one,
and a lock keeps two programs from changing a file at the same time.

**Sharing a server.** Job Radar opens many foreign websites, so systemd locks it in. It can't see the
files of other programs, can only write in its own data folder, and can't reach the private network.
It always waits for the other programs on the server, and it is the first to go when memory runs out.

**No night without an email.** If the reading takes too long, the email waits for it. If the server was
off at that time, both runs start when it is back. If Gmail has a problem, it is tried again. And in
all these cases, nobody gets the same email twice.

**Being a good guest.** Each site gets a few requests at a time, once a day. When a site is busy,
Job Radar waits. It says openly that it is a program, and when a site refuses it, it doesn't try to
get around that.

**Tests without a network.** They play night after night against pretend career sites that copy the
odd habits of the real ones, and one of them uses the website in a real browser.

## Try it on your computer

You need [conda](https://docs.conda.io) and Google Chrome.

```
conda env create -f environment.yml
conda activate job-radar
./radar add --list michigan https://www.sentinelone.com/jobs
./radar user you@example.com
./radar serve
```

Then open http://localhost:8000. `./radar collect` does the nightly run right away, and
`./radar preview` shows the email. `python -m pytest` runs the tests.

[SETUP.md](SETUP.md) has every step to run it on a server, with a domain and emails.

## What is where

| Path | What it does |
| --- | --- |
| `jobradar/sources/` | One reader for each hiring system |
| `jobradar/pages.py`, `titles.py`, `places.py`, `chrome.py`, `sitemap.py` | Reading all other web pages |
| `jobradar/collect.py`, `store.py` | The nightly run, and what it remembers |
| `jobradar/render.py`, `mailer.py`, `sending.py` | The emails |
| `jobradar/lists.py`, `links.py`, `config.py`, `files.py` | The files that people change |
| `jobradar/website.py`, `people.py`, `page/` | The website |
| `jobradar/cli.py`, `radar` | The commands |
| `deploy/` | Everything for the server |
| `tests/` | The tests |
| `data/` | Your own files. They stay on the server, and git ignores them |
