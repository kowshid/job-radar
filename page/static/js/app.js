// Starts the page, and switches between the lists, and between the pages: new jobs, applications and so on.

import { applications } from "./applications.js";
import { Companies } from "./companies.js";
import { ask, el, field, form, note } from "./dom.js";
import { jobs } from "./jobs.js";
import { settings } from "./settings.js";
import { titles } from "./titles.js";

const FOR_ALL_LISTS = new Map([
  ["applications", applications],
  ["titles", titles],
  ["settings", settings],
]);
const main = document.querySelector("main");
const nav = document.querySelector("nav");
let lists = [];
let list; // the one that is shown
let last = localStorage.getItem("list"); // the one that was shown the last time
let turn = 0; // counts the pages that were asked for, so a slow one never replaces a newer one

/** Show the page that is in the address, for example #companies/michigan. */
async function show() {
  const now = ++turn;
  const [asked, id] = location.hash.slice(1).split("/").map(decodeURIComponent);
  const page = asked === "companies" || FOR_ALL_LISTS.has(asked) ? asked : "jobs";
  list = lists.find((one) => one.id === id) ?? lists.find((one) => one.id === last) ?? lists[0];
  if (list) localStorage.setItem("list", (last = list.id));
  for (const link of nav.children) {
    const name = link.hash.slice(1).split("/")[0];
    if (!FOR_ALL_LISTS.has(name)) link.hash = address(name, list);
    if (name === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const node = await content(page).catch((error) => note(error.message));
  if (now !== turn) return;
  document.title = FOR_ALL_LISTS.has(page) || !list ? "Job Radar" : `${list.name} - Job Radar`;
  main.replaceChildren(...(FOR_ALL_LISTS.has(page) ? [] : [chooser(page)]), node);
}

function address(page, { id } = { id: "" }) {
  return `#${page}/${encodeURIComponent(id)}`;
}

async function content(page) {
  if (FOR_ALL_LISTS.has(page)) return FOR_ALL_LISTS.get(page)();
  if (!list) return note("There is no list yet. Make the first one, for example Michigan.");
  if (page === "jobs") return jobs(list);
  return new Companies(list, await ask(`/api/lists/${encodeURIComponent(list.id)}`), refresh).node;
}

/** The names of the lists, and a form for a new one. */
function chooser(page) {
  const names = lists.map((one) => {
    const link = el("a", { href: address(page, one) }, one.name);
    if (one === list) link.setAttribute("aria-current", "true");
    return link;
  });
  const name = el("input", { required: true, maxLength: 40, placeholder: "Michigan" });
  const create = form({ className: "new", hidden: lists.length > 0 }, "Make the list", add, field("Name of the list", name));
  const open = el("button", { className: "plain", hidden: !lists.length, onclick: toggle }, "New list");

  function toggle() {
    create.hidden = !create.hidden;
    if (!create.hidden) name.focus();
  }

  async function add() {
    const { id } = await ask("/api/lists", "POST", { name: name.value });
    location.hash = address("companies", { id });
    await refresh();
  }

  return el("div", {}, el("div", { className: "lists", role: "navigation", "aria-label": "Lists" }, names, open), create);
}

/** Get the lists again, because one was added or deleted. */
async function refresh() {
  ({ lists } = await ask("/api/lists"));
  await show();
}

document.querySelector("#logout").addEventListener("click", async () => {
  await ask("/logout", "POST");
  location.assign("/login");
});
addEventListener("hashchange", show);
refresh().catch((error) => main.replaceChildren(note(error.message)));
