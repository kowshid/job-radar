// The new jobs of the last nights, the same ones as in the email.

import { ask, count, day, el, field, note, outside } from "./dom.js";

const MOST_FOUND = 200;

export async function jobs({ id }) {
  const path = `/api/lists/${encodeURIComponent(id)}`;
  const { companies, nights } = await ask(path);
  if (!nights.length) {
    const first = companies.length ? "The first jobs come with the next email." : "Add some companies to this list first.";
    return note(`Nothing here yet. ${first}`);
  }

  const opened = new Map(); // the nights that were opened already
  const night = el(
    "select",
    { onchange: open },
    nights.map((one) => el("option", { value: one }, day(one, { weekday: "long" }))),
  );
  const search = el("input", { type: "search", oninput: draw });
  const result = el("div");

  async function open() {
    const asked = night.value;
    if (!opened.has(asked)) opened.set(asked, await ask(`${path}/nights/${asked}`).catch((error) => error));
    if (asked === night.value) draw();
  }

  function draw() {
    const shown = opened.get(night.value);
    if (!shown) return; // it is still loading
    const words = search.value.trim().toLowerCase();
    if (shown instanceof Error) result.replaceChildren(note(shown.message));
    else result.replaceChildren(...(words ? found(shown.jobs, words) : everything(shown)));
  }

  await open();
  const controls = [field("Went live on", night), field("Find", search)];
  return el("div", {}, el("div", { className: "controls" }, controls), result);
}

function everything(night) {
  const matching = night.jobs.filter((job) => job.match);
  const others = night.jobs.filter((job) => !job.match);
  const nodes = [];
  if (!night.jobs.length) nodes.push(note("No new jobs on this day."));
  if (matching.length) nodes.push(heading("Matching jobs", matching.length), strips(matching));
  if (others.length) nodes.push(heading("Other new jobs", others.length));
  for (const [company, some] of Map.groupBy(others, (job) => job.company)) nodes.push(folded(company, some));
  if (night.cut.length) {
    const more = `At most ${night.most_per_site} new jobs from one career page are shown. There were more at `;
    nodes.push(note(`${more}${night.cut.join(", ")}.`));
  }
  const pages = `${night.read.toLocaleString("en-US")} of ${count(night.links, "career page")}`;
  return [...nodes, note(`Job Radar read ${pages} that night, with ${count(night.open_jobs, "open job")}.`)];
}

function found(all, words) {
  const some = all.filter((job) => `${job.title} ${job.company} ${job.place}`.toLowerCase().includes(words));
  const nodes = [heading("Found", some.length), strips(some.slice(0, MOST_FOUND))];
  if (some.length > MOST_FOUND) nodes.push(note(`These are the first ${MOST_FOUND}. Type more to find fewer.`));
  return nodes;
}

const heading = (text, number) => el("h2", {}, `${text} `, el("span", {}, number.toLocaleString("en-US")));

/** One company's jobs. They are only drawn when you open it, because there can be thousands in all. */
function folded(company, some) {
  const box = el("details", {}, el("summary", {}, `${company} `, el("span", {}, count(some.length, "job"))));
  box.addEventListener("toggle", () => box.append(strips(some)), { once: true });
  return box;
}

function strips(some) {
  const strip = ({ title, company, place, match, url }) =>
    el("li", { className: match ? "match" : "" }, outside(url, title), el("span", {}, company), el("span", {}, place));
  return el("ul", { className: "jobs" }, some.map(strip));
}
