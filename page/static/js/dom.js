// Small helpers. Text always goes in as text, never as HTML, so a strange job title can't do any harm.

/** el("p", { className: "note" }, "Some text", anotherElement) */
export function el(tag, settings = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(settings)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name in node) node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.flat());
  return node;
}

/** A link that opens in a new tab. Only web addresses become links. */
export function outside(url, text) {
  if (!/^https?:\/\//i.test(url)) return el("span", {}, text);
  return el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text);
}

/** A form field with its label above it. */
export function field(label, input, hint = "") {
  return el("label", { className: "field" }, el("span", {}, label), input, hint ? el("small", {}, hint) : []);
}

export const note = (text) => el("p", { className: "note" }, text);

/** Fill a group with buttons that show only some of a list: [[name, words, number], ...] */
export function choices(group, kinds, chosen, choose) {
  const hadFocus = group.contains(document.activeElement);
  const button = ([name, words, number]) =>
    el(
      "button",
      { onclick: () => choose(name), "aria-pressed": String(name === chosen) },
      `${words} `,
      el("span", {}, number.toLocaleString("en-US")),
    );
  group.replaceChildren(...kinds.map(button));
  if (hadFocus) group.querySelector("[aria-pressed=true]")?.focus();
}

/** 1 job, 2 jobs, 1,000 jobs */
export function count(number, thing, things = `${thing}s`) {
  return `${number.toLocaleString("en-US")} ${number === 1 ? thing : things}`;
}

/** "2026-12-29" becomes "Dec 29", or "Dec 29, 2025" when it is another year. */
export function day(text, options = {}) {
  const year = text.slice(0, 4) === new Date().toISOString().slice(0, 4) ? undefined : "numeric";
  return new Date(text).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year,
    timeZone: "UTC",
    ...options,
  });
}

/** The day where this person is, such as "2026-12-31". */
export function today() {
  const now = new Date();
  return new Date(now - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

/** Get something from the server, or change something there. The message of an error is written for people. */
export async function ask(path, method = "GET", body = undefined) {
  const headers = { "X-Job-Radar": "1" };
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const keepalive = method === "PATCH"; // what somebody just typed still arrives when they close the page
  const response = await fetch(path, { method, headers, body, keepalive }).catch(() => null);
  if (!response) throw new Error("The server can't be reached. Try again in a minute.");
  if (response.status === 401) location.assign("/login");
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(answer.error ?? "The server has a problem. Try again in a minute.");
  return answer;
}

/** A form that says how it went. `send` returns what to say, and what goes wrong is shown the same way. */
export function form(settings, button, send, ...fields) {
  const said = el("p", { className: "note", role: "status" });
  const go = el("button", { className: "main" }, button);
  return el(
    "form",
    {
      ...settings,
      onsubmit: async (event) => {
        event.preventDefault();
        go.disabled = true;
        const [text, wrong] = await send().then(
          (answer) => [answer ?? "", false],
          (error) => [error.message, true],
        );
        said.textContent = text;
        said.classList.toggle("problem", wrong);
        go.disabled = false;
      },
    },
    fields,
    el("div", { className: "done" }, go, said),
  );
}

/** A form with one input and "Add" next to it. `add` gets what was typed, and that comes back if it can't be added. */
export function adder(label, input, add) {
  const send = async () => {
    const typed = input.value;
    input.value = "";
    input.focus();
    try {
      return await add(typed);
    } catch (error) {
      input.value ||= typed;
      throw error;
    }
  };
  return form({ className: "adder" }, "Add", send, field(label, input));
}
