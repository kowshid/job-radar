// The jobs that the person who is logged in applied to. Nobody else sees them.

import { ask, choices, day, el, field, form, note, outside, today } from "./dom.js";

const ALL = "All";
const PATH = "/api/applications";

const unsaved = new Set(); // notes that wait until somebody stops typing, or goes somewhere else
const sendAll = () => unsaved.forEach((send) => send());
addEventListener("hashchange", sendAll);
document.addEventListener("visibilitychange", sendAll);

export async function applications() {
  const { statuses, applications: mine } = await ask(PATH);
  const filters = el("div", { className: "filters", role: "group", "aria-label": "Show" });
  const search = el("input", { type: "search", oninput: draw });
  const controls = el("div", { className: "controls" }, filters, field("Find", search));
  const strips = new Map(); // one for each application, and they stay the same while other things change
  const list = el("ul", { className: "applications" });
  const nothing = note("");
  let chosen = ALL;

  function draw() {
    const words = search.value.trim().toLowerCase();
    const shown = mine.filter(
      (one) =>
        (chosen === ALL || one.status === chosen) &&
        `${one.position} ${one.company} ${one.notes} ${one.link}`.toLowerCase().includes(words),
    );
    for (const one of shown) if (!strips.has(one)) strips.set(one, strip(one));
    list.replaceChildren(...shown.map((one) => strips.get(one)));
    nothing.textContent = mine.length
      ? "No application fits this."
      : 'Nothing here yet. Paste the link of a job you applied to, or press "Mark as applied" next to a new job.';
    nothing.hidden = shown.length > 0;
    controls.hidden = !mine.length;
    drawFilters();
  }

  function drawFilters() {
    const number = (status) => mine.filter((one) => status === ALL || one.status === status).length;
    const kinds = [ALL, ...statuses].filter((status) => number(status) || status === chosen);
    choices(filters, mine.length ? kinds.map((status) => [status, status, number(status)]) : [], chosen, (status) => {
      chosen = status;
      draw();
    });
  }

  function strip(one) {
    const job = el("div", { className: "job" });
    const said = el("small", { role: "status" });
    const status = el(
      "select",
      { onchange: () => save({ status: status.value }).then(drawFilters) },
      statuses.map((name) => el("option", { selected: name === one.status }, name)),
    );
    const notes = el("textarea", { rows: 1, maxLength: 2000, placeholder: "Notes", value: one.notes, oninput: soon });
    const buttons = el(
      "div",
      { className: "buttons" },
      el("button", { className: "plain", onclick: edit }, "Edit"),
      el("button", { className: "plain", onclick: remove }, "Remove"),
    );
    const node = el("li", {}, job, status, notes, buttons);
    let waiting;
    let saving = Promise.resolve(); // one after the other, so an old note never replaces a newer one

    function update() {
      const name = nameOf(one);
      node.className = one.status.toLowerCase();
      job.replaceChildren(
        outside(one.link, name),
        el("span", {}, [one.company, one.day && day(one.day)].filter(Boolean).join(", ")),
        said,
      );
      status.setAttribute("aria-label", `Status of ${name}`);
      notes.setAttribute("aria-label", `Notes for ${name}`);
      for (const button of buttons.children) button.setAttribute("aria-label", `${button.textContent} ${name}`);
    }

    function say(text, wrong = false) {
      said.textContent = text;
      said.classList.toggle("problem", wrong);
    }

    function save(parts) {
      saving = saving
        .then(() => ask(PATH, "PATCH", { link: one.link, ...parts }))
        .then(
          (saved) => {
            Object.assign(one, saved);
            update();
            say("Saved.");
          },
          (error) => {
            status.value = one.status;
            say(`Not saved. ${error.message}`, true);
          },
        );
      return saving;
    }

    function soon() {
      say("");
      clearTimeout(waiting);
      waiting = setTimeout(send, 700);
      unsaved.add(send);
    }

    function send() {
      forget();
      save({ notes: notes.value });
    }

    function forget() {
      clearTimeout(waiting);
      unsaved.delete(send);
    }

    function edit() {
      const position = el("input", { value: one.position, maxLength: 200 });
      const company = el("input", { value: one.company, maxLength: 100 });
      const applied = el("input", { type: "date", value: one.day, required: true });
      const close = () => {
        update();
        node.replaceChildren(job, status, notes, buttons);
        buttons.firstChild.focus();
      };
      const change = async () => {
        const parts = { position: position.value, company: company.value, day: applied.value };
        Object.assign(one, await ask(PATH, "PATCH", { link: one.link, ...parts }));
        say("");
        close();
      };
      const fields = [field("Position", position), field("Company", company), field("Applied on", applied)];
      const shown = form({ className: "edit" }, "Save", change, ...fields);
      shown.lastChild.firstChild.after(el("button", { type: "button", onclick: close }, "Cancel"));
      node.replaceChildren(shown);
      position.focus();
    }

    async function remove() {
      if (!confirm(`Remove ${nameOf(one)}${one.company && one.position ? ` at ${one.company}` : ""} from your tracker?`)) return;
      forget();
      const next = node.nextElementSibling ?? node.previousElementSibling;
      await ask(PATH, "DELETE", { link: one.link }).then(
        () => {
          mine.splice(mine.indexOf(one), 1);
          draw();
          next?.querySelector(".buttons button:last-child")?.focus(); // for people who use the keyboard
        },
        (error) => alert(error.message),
      );
    }

    /** Read what is missing from the page of the job. */
    node.look = async () => {
      say("Reading the job's page...");
      const { application, problem } = await ask(`${PATH}/look`, "POST", { link: one.link }).catch((error) => ({
        problem: error.message,
      }));
      const { company, position } = application ?? one; // the rest may have changed in the meantime
      Object.assign(one, { company, position });
      const missing = [!position && "position", !company && "company"].filter(Boolean).join(" and the ");
      const why = problem ? `${problem[0].toUpperCase()}${problem.slice(1).replace(/\.$/, "")}.` : "";
      update();
      say(missing && `${why} Add the ${missing} with Edit.`.trim());
    };

    update();
    return node;
  }

  const inputs = {
    link: el("input", { required: true, maxLength: 2000, autocomplete: "off", placeholder: "https://" }),
    company: el("input", { maxLength: 100, autocomplete: "off" }),
    position: el("input", { maxLength: 200, autocomplete: "off" }),
    day: el("input", { type: "date", required: true }),
  };
  const labels = ["Link of the job", "Company (optional)", "Position (optional)", "Applied on"];
  const write = (typed) => Object.entries(inputs).forEach(([name, input]) => (input.value = typed[name] ?? ""));

  async function add() {
    const typed = Object.fromEntries(Object.entries(inputs).map(([name, input]) => [name, input.value]));
    write({ day: today() }); // at once, so the next link can be typed already
    inputs.link.focus();
    const one = await ask(PATH, "POST", typed).catch((error) => {
      if (!inputs.link.value) write(typed);
      throw error;
    });
    mine.unshift(one);
    mine.sort((a, b) => b.day.localeCompare(a.day));
    search.value = "";
    chosen = ALL;
    draw();
    if (!one.company || !one.position) strips.get(one).look();
    return "Added.";
  }

  write({ day: today() });
  draw();
  return el(
    "div",
    {},
    form({ className: "apply" }, "Add", add, ...Object.values(inputs).map((input, at) => field(labels[at], input))),
    controls,
    list,
    nothing,
  );
}

/** What to call it when nobody knows the position. */
function nameOf({ position, company, link }) {
  if (position) return position;
  return company ? `Job at ${company}` : `Job on ${link.split("/")[2]?.replace(/^www\./, "")}`;
}
