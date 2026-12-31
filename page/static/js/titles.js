// The job titles to look for, by section. Every change is saved at once.

import { adder, ask, el, note } from "./dom.js";

const KEEP_OUT = "Keep out"; // the titles without a section
const nameOf = (section) => section || KEEP_OUT;

export async function titles() {
  let now = await ask("/api/titles");
  const strips = new Map(now.sections.map(({ name }) => [name, el("ul", { className: "strips" })]));

  function draw(answer) {
    now = answer;
    for (const { name, titles } of now.sections) {
      strips.get(name).replaceChildren(...titles.map((title) => strip(name, title)));
    }
  }

  function strip(section, title) {
    const remove = async () => {
      const place = [...strips.get(section).children].indexOf(node);
      await ask("/api/titles", "DELETE", { section, title }).then(draw, (error) => alert(error.message));
      const left = strips.get(section).children;
      (left[Math.min(place, left.length - 1)]?.lastChild ?? document.body).focus(); // for people who use the keyboard
    };
    const button = el("button", { onclick: remove, "aria-label": `Remove ${title}`, title: "Remove" }, "x");
    const node = el("li", { className: section ? "" : "out" }, title, button);
    return node;
  }

  function block({ name }) {
    const input = el("input", { required: true, maxLength: 500, autocomplete: "off" });
    const add = async (titles) => {
      const before = new Map(now.sections.map(({ name, titles }) => [name, titles.length]));
      draw(await ask("/api/titles", "POST", { section: name, titles }));
      const moved = now.sections.filter((one) => one.titles.length < before.get(one.name)).map((one) => nameOf(one.name));
      if (moved.length) return `Moved here from ${moved.join(" and ")}.`;
      const here = now.sections.find((one) => one.name === name).titles.length;
      return here > before.get(name) ? "Added." : "That is here already.";
    };
    const about = "A job with one of these in its title goes to the other new jobs instead. For example: senior, intern.";
    return el(
      "section",
      {},
      el("h2", {}, nameOf(name)),
      el(
        "div",
        {},
        name ? [] : note(about),
        strips.get(name),
        adder(name ? `Add to ${name}` : "Add a title to keep out", input, add),
      ),
    );
  }

  draw(now);
  const rule =
    'A new job goes into a section when its title has one of these. Small differences don\'t matter: "solution architect" ' +
    'also finds Solutions Architect, and "IT analyst" also finds IT Business Analyst.';
  const how = "Changes count at once, also for the jobs of the last nights. Separate several titles with commas.";
  return el("div", { className: "titles" }, note(rule), note(how), now.sections.map(block));
}
