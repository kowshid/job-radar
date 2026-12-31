// The companies on one list, how they are doing, and the forms to add and remove them.

import { ask, count, day, el, field, form, note, outside } from "./dom.js";

const FILTERS = { all: "All", quiet: "Quiet", problem: "Could not check", new: "New" };

export class Companies {
  filter = "all";

  /** `changed` is called when the list itself is gone. */
  constructor(list, answer, changed) {
    this.list = list;
    this.changed = changed;
    this.path = `/api/lists/${encodeURIComponent(list.id)}`;
    this.filters = el("div", { className: "filters", role: "group", "aria-label": "Show" });
    this.search = el("input", { type: "search", oninput: () => this.#draw() });
    this.table = el("div");
    const about = [
      el("a", { href: `${this.path}/file`, download: "" }, "Download this list"),
      el("button", { className: "plain", onclick: () => this.#deleteList() }, "Delete this list"),
    ];
    this.node = el(
      "div",
      {},
      this.#adding(answer.companies.length === 0),
      el("div", { className: "controls" }, this.filters, field("Find", this.search)),
      this.table,
      el("p", { className: "note about-list" }, about),
    );
    this.#take(answer);
  }

  #adding(open) {
    const text = el("textarea", { rows: 4, placeholder: "Acme https://www.acme.com/careers\nhttps://jobs.lever.co/globex" });
    const file = el("input", { type: "file", accept: ".txt,.csv,.xlsx" });
    const send = async () => {
      const body = new FormData();
      body.set("text", text.value);
      if (file.files[0]) body.set("file", file.files[0]);
      const { added, known } = await ask(`${this.path}/companies`, "POST", body);
      text.value = file.value = "";
      await this.#load();
      const already = known ? ` ${known.toLocaleString("en-US")} ${known === 1 ? "was" : "were"} on the list already.` : "";
      const now = added ? " They are read now, which can take a few minutes." : "";
      return `Added ${count(added, "company", "companies")}.${already}${now}`;
    };
    const hint = "One company on each line: the link to its career page, with or without a name in front.";
    const fields = [field("Links", text, hint), field("Or a file (.txt, .csv or .xlsx)", file)];
    return el("details", { className: "adding", open }, el("summary", {}, "Add companies"), form({}, "Add", send, ...fields));
  }

  async #load() {
    this.#take(await ask(this.path));
  }

  /** Draw the companies. While new ones are read, look again every few seconds. */
  #take({ companies, looking }) {
    this.companies = companies;
    this.looking = looking;
    this.#draw();
    clearTimeout(this.timer);
    if (looking) {
      const again = () => this.node.isConnected && this.#load().catch(() => (this.timer = setTimeout(again, 10_000)));
      this.timer = setTimeout(again, 3_000);
    }
  }

  #draw() {
    const kinds = Object.keys(FILTERS).filter((kind) => kind === "all" || this.companies.some(({ state }) => state === kind));
    if (!kinds.includes(this.filter)) this.filter = "all";
    this.filters.replaceChildren(...kinds.map((kind) => this.#button(kind)));
    const words = this.search.value.trim().toLowerCase();
    const shown = this.companies.filter(
      ({ name, url, state }) =>
        (this.filter === "all" || state === this.filter) && `${name} ${url}`.toLowerCase().includes(words),
    );
    const head = ["Company", "Open jobs", "Last new job", "", ""].map((text) => el("th", { scope: "col" }, text));
    this.table.replaceChildren(
      shown.length
        ? el("table", {}, el("thead", {}, el("tr", {}, head)), el("tbody", {}, shown.map((one) => this.#row(one))))
        : note(this.companies.length ? "No company fits this." : "The list is empty."),
    );
  }

  /** A button that shows some of the companies. */
  #button(kind) {
    const number = this.companies.filter(({ state }) => kind === "all" || state === kind).length;
    const choose = () => {
      this.filter = kind;
      this.#draw();
    };
    const pressed = String(kind === this.filter);
    const total = el("span", {}, number.toLocaleString("en-US"));
    return el("button", { onclick: choose, "aria-pressed": pressed }, `${FILTERS[kind]} `, total);
  }

  #row({ name, url, open_jobs, last_new, state, note: text }) {
    const said = this.looking && text === "Not read yet" ? "Reading it now" : text;
    const remove = async () => {
      if (!confirm(`Remove ${name} from ${this.list.name}?`)) return;
      await ask(`${this.path}/companies`, "DELETE", { url }).then(
        () => this.#load(),
        (error) => alert(error.message),
      );
    };
    return el(
      "tr",
      { className: state },
      el("th", { scope: "row" }, outside(url, name)),
      el("td", { "data-label": "Open jobs" }, open_jobs === null ? "" : open_jobs.toLocaleString("en-US")),
      el("td", { "data-label": "Last new job" }, last_new && day(last_new)),
      el("td", { className: "said" }, said),
      el("td", {}, el("button", { className: "plain", onclick: remove, "aria-label": `Remove ${name}` }, "Remove")),
    );
  }

  async #deleteList() {
    const companies = count(this.companies.length, "company", "companies");
    if (!confirm(`Delete the list ${this.list.name} with ${companies}? It gets no more emails.`)) return;
    await ask(this.path, "DELETE").then(this.changed, (error) => alert(error.message));
  }
}
