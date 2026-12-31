// Who gets the emails, and the rules for them. They are the same for every list.

import { adder, ask, el, field, form, note } from "./dom.js";

export async function settings() {
  const [{ subscribers }, now] = await Promise.all([ask("/api/subscribers"), ask("/api/settings")]);
  return el("div", { className: "settings" }, people(subscribers), rules(now));
}

/** The subscribers. A change is saved at once. */
function people(subscribers) {
  const list = el("ul", { className: "strips" });
  const nobody = note("Nobody gets the emails yet.");

  function draw({ subscribers }) {
    nobody.hidden = subscribers.length > 0;
    list.replaceChildren(...subscribers.map(strip));
  }

  function strip(email) {
    const remove = async () => {
      if (!confirm(`Send no more emails to ${email}?`)) return;
      await ask("/api/subscribers", "DELETE", { email }).then(draw, (error) => alert(error.message));
    };
    const button = el("button", { onclick: remove, "aria-label": `Remove ${email}` }, "Remove");
    return el("li", {}, email, button);
  }

  const input = el("input", { type: "email", required: true, autocomplete: "off" });
  const add = async (email) => {
    draw(await ask("/api/subscribers", "POST", { email }));
    return "Added.";
  };
  draw({ subscribers });
  return el(
    "section",
    {},
    el("h2", {}, "Subscribers"),
    el(
      "div",
      {},
      note("They get the emails of all lists. At most 5 people."),
      nobody,
      list,
      adder("Add an email address", input, add),
    ),
  );
}

function rules(now) {
  const number = (value) => el("input", { type: "number", min: 1, max: 1000, required: true, value });
  const onlyUs = el("input", { type: "checkbox", checked: now.only_us });
  const quietDays = number(now.quiet_days);
  const mostPerSite = number(now.most_per_site);

  async function save() {
    await ask("/api/settings", "PUT", {
      only_us: onlyUs.checked,
      quiet_days: quietDays.valueAsNumber,
      most_per_site: mostPerSite.valueAsNumber,
    });
    return "Saved. The next nightly run uses it.";
  }

  return el(
    "section",
    {},
    el("h2", {}, "Rules"),
    form(
      {},
      "Save",
      save,
      el("label", { className: "check" }, onlyUs, "Only jobs in the US. Jobs that don't say where they are stay too."),
      field("Days until a company is quiet", quietDays, "After so many days without a new job, the email lists it as quiet."),
      field("Most new jobs from one career page in a day", mostPerSite, "The ones in a section come first, then the newest."),
    ),
  );
}
