// Starts the page and switches between the new jobs and the companies.

import { Companies } from "./companies.js";
import { el, read } from "./dom.js";
import { Jobs } from "./jobs.js";

const main = document.querySelector("main");
const nav = document.querySelector("nav");

async function start() {
  const radar = await read("radar.json");
  const pages = { jobs: new Jobs(radar), companies: new Companies(radar) };

  /** Show the page that is in the address, for example #companies. */
  function show() {
    const asked = location.hash.slice(1);
    const name = Object.hasOwn(pages, asked) ? asked : "jobs";
    for (const link of nav.children) {
      if (link.hash === `#${name}`) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    main.replaceChildren(pages[name].node);
  }

  addEventListener("hashchange", show);
  show();

  const code = document.querySelector("#code");
  code.href = `https://github.com/${radar.repo}`;
  code.hidden = !radar.repo;
}

start().catch(() => {
  main.replaceChildren(el("p", { className: "note" }, "The jobs could not be loaded. Reload the page to try again."));
});
