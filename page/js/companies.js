// The career pages on the list, and how they are doing.

import { day, el, field, outside } from "./dom.js";

const FILTERS = { all: "All", quiet: "Quiet", problem: "Could not check", waiting: "Not checked yet" };

export class Companies {
  filter = "all";

  constructor({ companies, repo }) {
    this.companies = companies;
    this.buttons = Object.keys(FILTERS).flatMap((filter) => this.#button(filter));
    this.search = el("input", { type: "search", oninput: () => this.#draw() });
    this.list = el("div");
    const filters = el("div", { className: "filters", role: "group", "aria-label": "Show" }, this.buttons);
    this.node = el("div", {}, el("div", { className: "controls" }, filters, field("Find", this.search)), this.list);
    if (repo) {
      const form = (name, text) => outside(`https://github.com/${repo}/issues/new?template=${name}.yml`, text);
      const forms = [form("add-links", "Add companies"), " or ", form("remove-companies", "remove companies")];
      this.node.prepend(el("p", { className: "about" }, forms, ". This only works for the owner of the repo."));
    }
    this.#draw();
  }

  /** A button that shows some of the companies, unless there are none of that kind. */
  #button(filter) {
    const number = this.companies.filter(({ state }) => filter === "all" || state === filter).length;
    if (!number && filter !== "all") return [];
    const choose = () => {
      this.filter = filter;
      this.#draw();
    };
    const total = el("span", {}, number.toLocaleString("en-US"));
    return [el("button", { value: filter, onclick: choose }, `${FILTERS[filter]} `, total)];
  }

  #draw() {
    for (const button of this.buttons) button.setAttribute("aria-pressed", String(button.value === this.filter));
    const words = this.search.value.trim().toLowerCase();
    const shown = this.companies.filter(
      ({ name, url, state }) =>
        (this.filter === "all" || state === this.filter) && `${name} ${url}`.toLowerCase().includes(words),
    );
    const head = ["Company", "Open jobs", "Last new job", ""].map((text) => el("th", { scope: "col" }, text));
    this.list.replaceChildren(
      shown.length
        ? el("table", {}, el("thead", {}, el("tr", {}, head)), el("tbody", {}, shown.map(row)))
        : el("p", { className: "note" }, this.companies.length ? "No company fits this." : "The list is empty."),
    );
  }
}

function row({ name, url, open_jobs, last_new, state, note }) {
  return el(
    "tr",
    { className: state },
    el("th", { scope: "row" }, outside(url, name)),
    el("td", { "data-label": "Open jobs" }, open_jobs === null ? "" : open_jobs.toLocaleString("en-US")),
    el("td", { "data-label": "Last new job" }, last_new && day(last_new)),
    el("td", {}, note),
  );
}
