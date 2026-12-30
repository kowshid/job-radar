# Set up Job Radar

You need a GitHub account, a Gmail account and a free Cloudflare account. You also need Google
Chrome on your Mac, because some career pages only show their jobs in a browser.

Everybody can read this repo: the companies on your list, the titles and places in `config.yml`, the
jobs that were found, and the logs of all runs. Email addresses and passwords are GitHub secrets, so
nobody sees those. Don't put anything personal in the repo, such as the jobs you applied to. Old
versions of a file stay in the history, also after you delete it.

## The steps

### 1. Install it on your Mac

```
conda env create -f environment.yml
conda activate job-radar
python -m pytest -q
```

If you don't have Google Chrome and don't want it, also run `python -m playwright install chromium`.

### 2. Add career pages

Put the links in a file, one on each line. You can put the company's name in front of a link.

```
python -m jobradar add < my-links.txt
```

This opens every link and says how many jobs it found, so 100 links take a few minutes. At the end
it lists the links that need a look. To see what it finds on one page without saving anything:

```
python -m jobradar check https://www.sentinelone.com/jobs
```

The job titles that go to the top of the email are in `config.yml`.

### 3. Put it on GitHub

If you don't have the `gh` command yet: `brew install gh`, then
`gh auth login --git-protocol https --web --scopes workflow`.

```
sed -i '' "s/YOUR_GITHUB_NAME/$(gh api user --jq .login)/" README.md timer/wrangler.toml
git init -b main
git config user.email "$(gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"')"
git add -A
git commit -m "Start Job Radar"
gh repo create job-radar --public --source . --push \
  --description "Reads career pages every night and emails the jobs that went live that day" \
  --homepage "https://$(gh api user --jq .login).github.io/job-radar/"
gh api --silent --method POST "repos/{owner}/{repo}/pages" -f build_type=workflow
```

- `sed` puts your GitHub name in the two files that need it.
- `git config` keeps your own email address out of the commits. GitHub made this other one for you.
- The last line turns on the web page. From the first run in step 5 on, it is at
  `https://YOUR_GITHUB_NAME.github.io/job-radar/`.

### 4. Connect Gmail

1. Turn on 2-Step Verification for your Google account, if it isn't on yet:
   https://myaccount.google.com/security
2. Make an app password: https://myaccount.google.com/apppasswords
3. Save three secrets. Each command asks for the value. `SUBSCRIBERS` is who gets the email: at most
   5 addresses, with commas between them. Then send a test email:

   ```
   gh secret set SUBSCRIBERS
   gh secret set GMAIL_ADDRESS
   gh secret set GMAIL_APP_PASSWORD
   gh workflow run send.yml -f test=true
   ```

### 5. Do a first run

```
gh workflow run collect.yml
gh run watch
```

This also shows whether the career sites answer GitHub's servers. If one refuses, the email
lists it under "Could not check".

The first email comes a minute later. (After 22:00 UTC, it comes at 00:00 UTC.) It says how many
open jobs each company has. From then on you see what is new.

### 6. Start the timer

GitHub can start scheduled runs hours late around midnight UTC. A tiny Cloudflare Worker starts
them on time instead. You need Node for this step (`brew install node`).

1. Make a GitHub token: https://github.com/settings/personal-access-tokens/new?name=job-radar-timer&expires_in=365&actions=write
   Under "Repository access", choose "Only select repositories" and pick `job-radar`.
2. Send the timer to Cloudflare. The last command asks for the token:

   ```
   cd timer
   npx wrangler login
   npx wrangler deploy
   npx wrangler secret put GITHUB_TOKEN
   ```

   On a new account, `deploy` asks to register a workers.dev subdomain. Say yes and pick any name.
   Wrangler may also suggest a newer tool called `cf`. You don't need it here.

The next evening, check the Actions tab: "Collect jobs" should start at 23:00 UTC and "Send
email" at 23:57 UTC. If not, `npx wrangler tail` shows what the timer says.

When the token runs out, make a new one and run the last command again. Until then GitHub's own
schedule takes over, so the email still comes, but it can be late.

## Add and remove companies

**With a form.** There is one to [add companies](../../issues/new?template=add-links.yml) and one to
[remove companies](../../issues/new?template=remove-companies.yml). They work in any browser, also on
your phone, and the web page has links to them. Write one company on each line. About a minute later
the form says what happened to each of them. A long list takes a few minutes. Forms from other
people do nothing.

**With one click.** This command copies a bookmark that fills in the form for adding:

```
echo "javascript:void open('https://github.com/$(gh api user --jq .login)/job-radar/issues/new?template=add-links.yml&links='+encodeURIComponent(location.href))" | pbcopy
```

Make a new bookmark in your browser and paste it as the address. Then click it on any career page.

**In the terminal.** This is the best way for hundreds of links at once. Pull first, because the
forms and the nightly run save here too.

```
git pull
python -m jobradar add < ~/more-links.txt
git commit -am "Add companies"
git push
```

`python -m jobradar list` shows all companies, and `python -m jobradar remove SentinelOne` takes
one off the list. Commit and push after that too.

Good to know:

- Job Radar knows 20 hiring systems: Workday, Greenhouse, Lever, Ashby, SmartRecruiters, Oracle,
  ADP (two kinds), UKG, Paycor, Paylocity, Paycom, Dayforce, isolved, Zoho Recruit, Phenom, Radancy,
  SuccessFactors, BrassRing and Sense.
- Any other page is read like a person reads it. This can miss a job with an unusual title, and now
  and then it takes something else for a job.
- A few very large sites (Tesla, Amazon) are only read in part or not at all. For large sites, tick
  filters on the page first, such as a place or a kind of work, and add the link after that.
- If it can't find the system by itself, name it after the link:
  `https://www.sentinelone.com/jobs greenhouse:sentinellabs`
- Company names are in `links.csv`. Change them there if you like. `system` says how a link is read:
  `page` is the plain web page, `chrome` the same page in Chrome.

## Change what you get

**Who gets the email.** Run `gh secret set SUBSCRIBERS` again, with the full list. GitHub never
shows the old one.

**Everything else** is in `config.yml`: the job titles that go to the top of the email, the places
(`[usa]` means anywhere in the US), the number of days before a company counts as quiet, and the most
new jobs from one page in one day.

That last limit is 100. If a page has more new jobs, the ones that match your titles come first,
then the newest, and the email says which page had more. Job Radar still reads the whole list of a
page, because a new job can be anywhere on it. Only where a site can sort its jobs by date, it reads
just the newest 100.

**The web page.** The files are in `page/`. To see it on your Mac, run
`python -m jobradar page` and then `python -m http.server -d site`, and open http://localhost:8000.
A push puts your changes online.

## What it costs

Nothing. GitHub doesn't count the minutes of a public repo, GitHub Pages is free for it, and the
timer stays far below the limits of Cloudflare's free plan.

## When something is wrong

- **No email at 00:00 UTC.** Open the Actions tab and look at the last "Collect jobs" and "Send
  email" runs. The error message says what to do. An email that could not be sent goes out with
  the next one.
- **"Publish the page" fails.** The web page is not turned on yet. Run the last command of step 3,
  then `gh workflow run page.yml`.
- **A company under "Could not check".** The reason is next to it. If it stays there for days, run
  `python -m jobradar check LINK` on your Mac. If that works, the site refuses GitHub's servers.
- **A page shows the wrong jobs, or none.** `python -m jobradar check LINK` lists what it finds. With
  `--save` it also puts the page in `check.zip`, the way the program sees it. That helps to find out
  why. If a company moved its jobs to another system, remove the link and add it again.
