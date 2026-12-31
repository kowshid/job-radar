// The new jobs of the last nights, in the same sections as in the email.

import { ask, choices, count, day, el, field, note, outside } from "./dom.js";

const ALL = "all";
const OTHER = ""; // the jobs without a section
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
  const filters = el("div", { className: "filters", role: "group", "aria-label": "Show" });
  const result = el("div");
  let chosen = ALL;

  async function open() {
    const asked = night.value;
    if (!opened.has(asked)) opened.set(asked, await ask(`${path}/nights/${asked}`).catch((error) => error));
    if (asked === night.value) draw();
  }

  function draw() {
    const shown = opened.get(night.value);
    if (!shown) return; // it is still loading
    if (shown instanceof Error) {
      filters.replaceChildren();
      result.replaceChildren(note(shown.message));
      return;
    }
    const sections = new Map();
    for (const name of [...shown.sections, OTHER]) {
      const some = shown.jobs.filter((job) => job.section === name);
      if (some.length) sections.set(name, some);
    }
    if (!sections.has(chosen)) chosen = ALL;
    const kinds = [...sections].map(([name, some]) => [name, name || "Other", some.length]);
    choices(filters, kinds.length > 1 ? [[ALL, "All", shown.jobs.length], ...kinds] : [], chosen, (name) => {
      chosen = name;
      draw();
    });
    const words = search.value.trim().toLowerCase();
    const wanted = chosen === ALL ? sections : new Map([[chosen, sections.get(chosen)]]);
    result.replaceChildren(...(words ? found([...wanted.values()].flat(), words) : everything(wanted, shown)));
  }

  await open();
  const controls = [field("Went live on", night), field("Find", search)];
  return el("div", {}, el("div", { className: "controls" }, controls), filters, result);
}

function everything(sections, night) {
  const nodes = night.jobs.length ? [] : [note("No new jobs on this day.")];
  for (const [name, some] of sections) {
    nodes.push(heading(name || "Other new jobs", some.length));
    if (name) nodes.push(strips(some));
    else for (const [company, jobs] of Map.groupBy(some, (job) => job.company)) nodes.push(folded(company, jobs));
  }
  if (night.cut.length) {
    const more = `At most ${night.most_per_site} new jobs from one career page are shown. There were more at `;
    nodes.push(note(`${more}${night.cut.join(", ")}.`));
  }
  const pages = `${night.read.toLocaleString("en-US")} of ${count(night.links, "career page")}`;
  return [...nodes, note(`Job Radar read ${pages} that night, with ${count(night.open_jobs, "open job")}.`)];
}

function found(some, words) {
  some = some.filter((job) => `${job.title} ${job.company} ${job.place}`.toLowerCase().includes(words));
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
  const strip = ({ title, company, place, section, url }) =>
    el("li", { className: section ? "match" : "" }, outside(url, title), el("span", {}, company), el("span", {}, place));
  return el("ul", { className: "jobs" }, some.map(strip));
}
