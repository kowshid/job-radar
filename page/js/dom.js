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
export function field(label, input) {
  return el("label", { className: "field" }, el("span", {}, label), input);
}

/** 1 job, 2 jobs, 1,000 jobs */
export function count(number, thing) {
  return `${number.toLocaleString("en-US")} ${thing}${number === 1 ? "" : "s"}`;
}

/** "2026-12-29" becomes "Dec 29", or "Dec 29, 2025" when it is another year. Every day is a UTC day. */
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

export async function read(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} could not be loaded (${response.status})`);
  return response.json();
}
