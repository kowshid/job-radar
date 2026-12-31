# Job Radar

Every night, Job Radar reads the career pages of the companies on your lists and sends an email with
the jobs that went live that day. You can have a list for each state, and each list has its own email.
A small website shows the new jobs, changes the lists, and keeps track of the jobs you applied to.

![The website, here with made-up companies](.github/website.png)

## What it does

- It finds a new job anywhere on a career page, not only on the first page of the list.
- The emails arrive at 07:00 UTC all year round, which is late at night in the US. Jobs with a title you
  look for are at the top, in five sections: software, DevOps, IT, data and cyber security. All others
  are counted for each company and listed in the attached file.
- Jobs in other countries are left out. Jobs that don't say where they are stay in.
- It says which companies had no new job for 15 days, and which pages could not be read.
- The website is only for people with a login. They can see the new jobs, and add and remove companies,
  job titles and the people who get the emails.
- Each of them has a tracker for applications that the others can't see. One click next to a new job puts it
  there. For any other job, the link is enough, and Job Radar looks for the company and the position on its page.
- There is no database. Everything is in one folder, in files that you can open: a list is a text,
  CSV or Excel file with one company on each line.

![The tracker, also with made-up companies](.github/applications.png)

## How it works

```mermaid
flowchart LR
    pages["Career pages"] -- 06:00 UTC --> collect["Collect jobs"]
    lists["Your lists<br>.txt .csv .xlsx"] --> collect
    collect --> data["What it remembers<br>plain files"]
    data -- 07:00 UTC --> send["Send emails<br>one for each list"]
    data --> website["Website<br>nginx, gunicorn, Flask"]
    website --> lists
    website --> tracker["Applications<br>a file for each person"]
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

**Finding a title that everybody writes differently.** "Cyber security" should also find a Cybersecurity
Analyst, "solution architect" a Solutions Architect, and "IT analyst" an IT Business Analyst. So hyphens and
plurals don't count, a word can be in two parts, and up to two other words can stand in between. On 13,000
real job titles, this found 88 more jobs than the exact words, and nearly all of them were right.

**Finding the job behind a link.** Somebody who adds an application only has to paste its link. Many pages
describe their job in a hidden block for Google, and most of the others name it in their title, but each hiring
system writes that title in its own way. When nothing says it clearly, the field stays empty, because a wrong name
is worse than none. I tried this with 4,000 real job titles, written the way five kinds of sites do it: only one came
out wrong, and at worst about one in ten stayed empty.

**Files instead of a database.** The website, the nightly run and a person with a text editor can all
change the same files. Every change is written to a new file that then takes the place of the old one,
and a lock keeps two programs from changing a file at the same time.

**Sharing a server.** Another website on the same server matters more, so systemd keeps Job Radar small. It
only gets the time of the CPU that nobody else wants, and at most 1.5 GB of memory at night. When a page needs
too much of it in Chrome, that page gets a second try later, with nothing next to it. The website takes no
memory at all until somebody opens it: systemd listens on its port, starts it for a visitor within a second,
and it ends itself after five minutes without one. Because Job Radar opens many foreign websites, it is also
locked in. It can't see the files of other programs and can't reach the private network.

**No night without an email.** If the reading takes too long, the email waits for it. If the server was
off at that time, both runs start when it is back. If Gmail has a problem, it is tried again. And in
all these cases, nobody gets the same email twice.

**Being a good guest.** Each site gets at most four requests a second, once a day. A hiring system counts
as one site, no matter how many companies use it. When a site says that this is too much, Job Radar
waits and then asks more slowly, and after five refusals it leaves the site alone until the next night.
Workday is stricter than others, so it gets one request every three seconds, and only for the newest jobs.
Job Radar says openly that it is a program, and when a site refuses it, it doesn't try to get around that.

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

Then open http://localhost:7152. `./radar collect` does the nightly run right away, and
`./radar preview` shows the email. `python -m pytest` runs the tests.

[SETUP.md](SETUP.md) has every step to run it on a server, with a domain and emails.

## What is where

| Path | What it does |
| --- | --- |
| `jobradar/sources/` | One reader for each hiring system |
| `jobradar/pages.py`, `titles.py`, `places.py`, `chrome.py`, `sitemap.py` | Reading all other web pages |
| `jobradar/collect.py`, `store.py` | The nightly run, and what it remembers |
| `jobradar/match.py` | Which section a job belongs to |
| `jobradar/render.py`, `mailer.py`, `sending.py` | The emails |
| `jobradar/applications.py`, `job_page.py` | The tracker, and reading the page of one job |
| `jobradar/lists.py`, `links.py`, `config.py`, `files.py` | The files that people change |
| `jobradar/website.py`, `people.py`, `page/` | The website |
| `jobradar/cli.py`, `radar` | The commands |
| `deploy/` | Everything for the server |
| `tests/` | The tests |
| `data/` | Your own files. They stay on the server, and git ignores them |
