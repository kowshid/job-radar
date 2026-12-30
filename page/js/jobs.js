// The new jobs of the last nights, the same ones as in the email.

import { count, day, el, field, outside, read } from "./dom.js";

const MOST_FOUND = 200;

export class Jobs {
  nights = new Map(); // the nights that were opened already

  constructor(radar) {
    this.night = el(
      "select",
      { onchange: () => this.#open() },
      radar.nights.map((night) => el("option", { value: night }, day(night, { weekday: "long" }))),
    );
    this.search = el("input", { type: "search", oninput: () => this.#draw() });
    this.result = el("div");

    const pages = count(radar.companies.length, "career page");
    const about = `Every night, Job Radar reads ${pages} and sends an email with the jobs that went live that day.`;
    this.node = el("div", {}, el("p", { className: "about" }, about));
    if (radar.nights.length) {
      const controls = [field("Went live on (UTC)", this.night), field("Find", this.search)];
      this.node.append(el("div", { className: "controls" }, controls), this.result);
      this.#open();
    } else {
      this.node.append(note("Nothing here yet. The first jobs come after the first nightly check."));
    }
  }

  async #open() {
    const night = this.night.value;
    if (!this.nights.has(night)) this.nights.set(night, await read(`nights/${night}.json`).catch(() => null));
    this.#draw();
  }

  #draw() {
    const night = this.nights.get(this.night.value);
    if (night === undefined) return; // it is still loading
    const words = this.search.value.trim().toLowerCase();
    if (!night) this.result.replaceChildren(note("This night could not be loaded. Reload the page to try again."));
    else if (words) this.result.replaceChildren(...found(night.jobs, words));
    else this.result.replaceChildren(...everything(night));
  }
}

function everything(night) {
  const matching = night.jobs.filter((job) => job.match);
  const others = night.jobs.filter((job) => !job.match);
  const nodes = [];
  if (!night.jobs.length) nodes.push(note("No new jobs on this day."));
  if (matching.length) nodes.push(heading("Matching jobs", matching.length), list(matching));
  if (others.length) nodes.push(heading("Other new jobs", others.length));
  for (const [company, jobs] of Map.groupBy(others, (job) => job.company)) nodes.push(folded(company, jobs));
  if (night.cut.length) {
    const more = `At most ${night.most_per_site} new jobs from one career page are shown. There were more at `;
    nodes.push(note(`${more}${night.cut.join(", ")}.`));
  }
  const pages = `${night.read.toLocaleString("en-US")} of ${count(night.links, "career page")}`;
  return [...nodes, note(`Job Radar read ${pages} that night, with ${count(night.open_jobs, "open job")}.`)];
}

function found(jobs, words) {
  const some = jobs.filter((job) => `${job.title} ${job.company} ${job.place}`.toLowerCase().includes(words));
  const nodes = [heading("Found", some.length), list(some.slice(0, MOST_FOUND))];
  if (some.length > MOST_FOUND) nodes.push(note(`These are the first ${MOST_FOUND}. Type more to find fewer.`));
  return nodes;
}

const note = (text) => el("p", { className: "note" }, text);

const heading = (text, number) => el("h2", {}, `${text} `, el("span", {}, number.toLocaleString("en-US")));

/** One company's jobs. They are only drawn when you open it, because there can be thousands in all. */
function folded(company, jobs) {
  const box = el("details", {}, el("summary", {}, `${company} `, el("span", {}, count(jobs.length, "job"))));
  box.addEventListener("toggle", () => box.append(list(jobs)), { once: true });
  return box;
}

function list(jobs) {
  const strip = ({ title, company, place, match, url }) =>
    el("li", { className: match ? "match" : "" }, outside(url, title), el("span", {}, company), el("span", {}, place));
  return el("ul", { className: "jobs" }, jobs.map(strip));
}
