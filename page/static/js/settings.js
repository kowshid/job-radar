// The settings, the same for every list.

import { ask, el, field, form } from "./dom.js";

export async function settings() {
  const now = await ask("/api/settings");
  const lines = (values, rows) => el("textarea", { rows, value: values.join("\n") });
  const number = (value) => el("input", { type: "number", min: 1, max: 1000, required: true, value });
  const read = (input) => input.value.split("\n").map((line) => line.trim()).filter(Boolean);

  const subscribers = lines(now.subscribers, 5);
  const titles = lines(now.titles, 12);
  const notTitles = lines(now.not_titles, 4);
  const onlyUs = el("input", { type: "checkbox", checked: now.only_us });
  const quietDays = number(now.quiet_days);
  const mostPerSite = number(now.most_per_site);

  async function save() {
    await ask("/api/settings", "PUT", {
      subscribers: read(subscribers),
      titles: read(titles),
      not_titles: read(notTitles),
      only_us: onlyUs.checked,
      quiet_days: quietDays.valueAsNumber,
      most_per_site: mostPerSite.valueAsNumber,
    });
    return "Saved. The next nightly run uses it.";
  }

  return form(
    { className: "settings" },
    "Save",
    save,
    el("h2", {}, "Settings"),
    field("Who gets the emails", subscribers, "One address on each line, at most 5. Everybody gets the email of every list."),
    field("Matching job titles", titles, "Jobs with one of these phrases in the title go to the top. One phrase on each line."),
    field("Never at the top", notTitles, "For example: senior, staff, principal or intern. One phrase on each line."),
    el("label", { className: "check" }, onlyUs, "Only jobs in the US. Jobs that don't say where they are stay too."),
    field("Days until a company is quiet", quietDays, "After so many days without a new job, the email lists it as quiet."),
    field("Most new jobs from one career page in a day", mostPerSite, "The ones that match come first, then the newest."),
  );
}
