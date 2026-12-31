# Set up Job Radar on a server

You need a server with Ubuntu 24.04, a Gmail account, and a domain at Cloudflare if you want to open
the website from anywhere. A subdomain, such as `radar.example.com`, is fine too.

Everything is in one folder. Outside of it, there are only links to the files in `data/system`, and
Google Chrome, because some career pages only show their jobs in a browser. Chrome gets its updates
together with Ubuntu's own security updates.

## What it takes from the server

Other websites can run on the same server, and they come first.

| | |
| --- | --- |
| Port | 7152, only inside the server. You can change it at the top of `deploy/install.sh` |
| Memory, most of the time | Nothing. The website starts when somebody opens it, takes about 50 MB, and ends after 5 minutes without visitors. For a second or two, it needs twice as much when it reads the page of a job for your tracker |
| Memory, during the nightly run | At most 1.5 GB, for 10 to 45 minutes. If a career page needs more, only that page is given up |
| CPU | Only the time that no other program wants, and never more than one core |
| Disk | About 600 MB: 400 for Google Chrome, 200 for Python packages, and a few for your own files |

These limits are in `deploy/jobradar.slice`. They also count for `./radar collect` and the other commands that
read career pages.

## The steps

### 1. Install it

On the server:

```
mkdir -p ~/apps && cd ~/apps
git clone https://github.com/kowshid/job-radar.git
cd job-radar
deploy/install.sh
```

This also starts the nightly runs. At the end it says what is still missing.

### 2. Make a login

```
./radar user you@example.com
```

It asks for a password. The same command gives somebody a new password, and with `--remove` it takes a
login away. The website itself has no way to sign up. Everybody with a login can change the lists and the
settings, but has a tracker for applications of their own.

### 3. Connect Gmail

1. Turn on 2-Step Verification for your Google account, if it isn't on yet:
   https://myaccount.google.com/security
2. Make an app password: https://myaccount.google.com/apppasswords
3. Run this. It asks for the address and the app password, and sends a test email:

```
./radar gmail
```

### 4. Open the website

Before you have a domain, you can open the website from your own computer through an SSH tunnel:

```
ssh -L 7152:localhost:7152 you@your-server
```

As long as this runs, the website is at http://localhost:7152 (use Chrome or Firefox for this).

Under Settings, add the people who get the emails. Under Companies, make a list and add links to career
pages. Job titles shows what each section of the email looks for.

### 5. Connect your domain

1. In Cloudflare, open the domain, then DNS, Records. Add an A record with the IP address of the server.
   Its name is `radar` for `radar.example.com`, or `@` for the domain itself. Leave it on "Proxied".
2. Under SSL/TLS, Overview, choose the mode "Full (strict)".
3. Under SSL/TLS, Origin Server, Origin Certificates, select "Create Certificate" and leave everything as
   it is. The key format is PEM. Cloudflare then shows a certificate and a private key. Save them on the
   server as `data/private/origin.pem` and `data/private/origin.key`.
4. Tell Job Radar the domain:

```
deploy/install.sh radar.example.com
```

The website can take a while to open after this, because Cloudflare first makes its own certificate for a
new domain. You can see it under SSL/TLS, Edge Certificates.

The server has to accept visitors on the ports 80 and 443. If there is another website on it already,
it does.

## Your lists

Each file in `data/lists` is a list with its own email. The name of the file is the name of the list:
`michigan.txt` becomes "Michigan" and `dc.xlsx` becomes "DC". You can change these files by hand or on
the website, as you like. All of these lines work:

```
https://www.sentinelone.com/jobs
Corewell Health https://spectrumhealth.wd5.myworkdayjobs.com/CorewellHealthCareers/
SentinelOne, www.sentinelone.com/jobs greenhouse:sentinellabs
```

In a CSV or Excel file, each row is one company. If the first row has the names `company` and `url`,
those columns are used. Otherwise the link can be in any column.

To copy a list from your computer to the server:

```
scp dc.txt you@your-server:~/apps/job-radar/data/lists/
```

Good to know:

- Job Radar knows 21 hiring systems: Workday, Greenhouse, Lever, Ashby, SmartRecruiters, Oracle,
  ADP (two kinds), UKG, Paycor, Paylocity, Paycom, Dayforce, isolved, Zoho Recruit, Phenom, Radancy,
  SuccessFactors, Eightfold, BrassRing and Sense. It finds out by itself which one a link belongs to.
- Any other page is read like a person reads it. This can miss a job with an unusual title, and now
  and then it takes something else for a job.
- If a link has a filter, such as a place or a kind of work, only those jobs are read. For very large
  sites that is a good idea.
- A company can be on more than one list. Its page is still read only once.

## Job titles and sections

A new job goes into a section of the email when its title has one of the titles of that section. On the
website, under Job titles, you can add and remove them. This counts at once, also for the jobs of the last
nights on the website.

- Small differences don't matter. "Solution architect" also finds Solutions Architect, "cyber security" finds
  Cybersecurity, and "IT analyst" finds IT Business Analyst.
- One word finds a lot. "Data" also finds data centers, and "technical" also finds technical sales. Add
  "data center" or "technical sales" under Keep out, and those jobs go to the other new jobs instead.
- A job is only in one section. If it fits more than one, the words that come first in its title decide.

All of this is in `data/config.yml`, which is there after your first change on the website. In the file, you can
also rename the sections or add one.

## Applications

On the website, everybody can keep track of the jobs they applied to, with a status and notes. The others don't
see them there.

- "Mark as applied" next to a new job puts it into your tracker. This is only a note for you, and nothing goes
  to the company.
- For any other job, paste its link under Applications. If you leave the company and the position empty, Job Radar
  looks for them on the page of the job. LinkedIn, Indeed and Glassdoor don't let programs read their pages, so
  type them for jobs from there.
- Each person has a file in `data/private/applications`, with their email address as its name. Excel and Numbers
  can open it. To change something, use the website.
- There is only this one copy, and Job Radar makes no other. "Update it" below says how to keep one.
- The file stays when you take a login away. If somebody gets a new email address, give the file the new address
  as its name, and the applications are there again.

## The rules for an email

- The career pages are read at 06:00 UTC and the emails go out at 07:00 UTC, in summer and in winter. Both
  times are at the top of `jobradar/clock.py`. After you change them, run `deploy/install.sh` again.
- Only jobs in the US, and jobs that don't say where they are. If it is not clear whether a place is
  in the US, the job stays in.
- At most 100 new jobs from one page in one day. If there are more, the ones in a section come first, then
  the newest, and the email says which page had more.
- A company without a new job for 15 days is listed as quiet.

You can change all of this under Settings, or in `data/config.yml`.

## Commands

Run them in the folder of Job Radar. `./radar --help` shows all of them.

| Command | What it does |
| --- | --- |
| `./radar check LINK` | Shows the jobs that it finds on a page, and changes nothing |
| `./radar list` | Shows every company and how it is doing |
| `./radar add --list michigan LINK` | Adds a company. Without a link, you can paste many |
| `./radar remove --list michigan NAME` | Removes a company |
| `./radar look` | Reads the companies that are new on a list |
| `./radar collect` | Does the nightly run now |
| `./radar send --test` | Sends a short test email to all subscribers |

## Update it

```
cd ~/apps/job-radar
git pull
deploy/install.sh
```

Your own files are in `data`, and git never touches that folder. To keep a copy of them somewhere else,
copy that folder. It has passwords and applications in it, so keep the copy private.

## Turn it off

```
deploy/uninstall.sh
```

This stops everything and takes the links away. The folder and Google Chrome stay until you delete them.

## When something is wrong

- **No email at 07:00 UTC.** `journalctl -u job-radar-send -n 50` says why, and
  `journalctl -u job-radar-collect -n 50` shows the reading before it. An email that could not be sent is
  tried again a few times, and then on the next three nights.
- **The website is not there.** `systemctl status job-radar.socket` shows whether it waits for visitors, and
  `journalctl -u job-radar -n 50` shows why it did not start.
- **Cloudflare shows error 526.** The certificate on the server is not right. Do step 5 again.
- **A company has the note "Could not check".** The reason is next to it. If it stays there for days, run
  `./radar check LINK` on your own computer. If that works, the site refuses the server.
- **A site asked for fewer requests (429).** It is asked again the next night, before the others. Don't start
  more runs by hand on that day, because the site counts every request.
- **A page shows the wrong jobs, or none.** `./radar check LINK` lists what it finds. With `--save` it
  also puts the page in `check.zip`, the way the program sees it. That helps to find out why.
