// The absence that starts when everyone has left: its fields, for the whole house or for one agenda,
// and the banner of the agendas away on their own.

const V = new URL(import.meta.url).search;
const { esc, friendlyName } = await import(`./agenda-lib.js${V}`);

// minutes; a whole day by default, so that work and school start nothing
const DELAYS = [15, 30, 60, 120, 240, 480, 720, 1440, 2880];
const delayText = (minutes) => (minutes % 60 ? `${minutes} min` : `${minutes / 60} h`);

/** Stored settings as the form edits them, everyone being no one in particular. */
export const formWatch = (stored) => ({ zone: "zone.home", delay: 1440, people: [], ...stored });

/** The form as the server stores it. */
export const storedWatch = ({ zone, delay, people }) => (people.length ? { zone, delay, people } : { zone, delay });

const sorted = (hass, ids) => ids.sort((a, b) => friendlyName(hass, a).localeCompare(friendlyName(hass, b)));

/** The people something locates, as the server counts them. */
const everyone = (hass) =>
  Object.keys(hass.states).filter(
    (id) => id.startsWith("person.") && hass.states[id].attributes.device_trackers?.length !== 0,
  );

/** Who is in the zone, as long as the form is what was saved. */
function whereabouts(hass, watch, saved, people, T) {
  if (!saved || !people) return [];
  const where = ({ zone, people: ids }) => JSON.stringify([zone, [...ids].sort()]);
  if (where(watch) !== where(formWatch(saved))) return [];
  const names = (ids) => ids.map((id) => friendlyName(hass, id)).join(", ");
  const lines = [];
  if (people.unknown.length) lines.push(T.auto_absence_unknown(names(people.unknown)));
  if (people.here.length) lines.push(T.auto_absence_here(names(people.here)));
  else if (people.away.length) lines.push(T.auto_absence_nobody);
  else if (!people.unknown.length) lines.push(T.auto_absence_no_one);
  return lines;
}

/** The zone, the delay and the people. saved and people are what the server has. */
export function watchFields(hass, watch, { saved, people, T }) {
  const zones = sorted(
    hass,
    Object.keys(hass.states).filter((id) => id.startsWith("zone.")),
  ).sort((a, b) => (b === "zone.home") - (a === "zone.home"));
  const delays = [...new Set([...DELAYS, watch.delay])].sort((a, b) => a - b);
  const ids = sorted(hass, [...new Set([...everyone(hass), ...watch.people])]);
  const counts = (id) => !watch.people.length || watch.people.includes(id);
  const who =
    ids.length > 1
      ? `<div class="fld"><span>${esc(T.auto_absence_people)}</span><div class="kinds">${ids
          .map(
            (id) =>
              `<button type="button" class="kind ${counts(id) ? "on" : ""}" data-auto-person="${esc(id)}" aria-pressed="${counts(id)}"><ha-icon icon="mdi:${counts(id) ? "account-check" : "account-off-outline"}"></ha-icon>${esc(friendlyName(hass, id))}</button>`,
          )
          .join("")}</div></div>`
      : "";
  return `<div class="row pairs">
      <label class="fld sm"><span>${esc(T.auto_absence_zone)}</span><select class="inp" data-auto-zone>${zones
        .map(
          (id) =>
            `<option value="${esc(id)}" ${id === watch.zone ? "selected" : ""}>${esc(friendlyName(hass, id))}</option>`,
        )
        .join("")}</select></label>
      <label class="fld sm"><span>${esc(T.auto_absence_after)}</span><select class="inp" data-auto-delay>${delays
        .map((d) => `<option value="${d}" ${d === watch.delay ? "selected" : ""}>${delayText(d)}</option>`)
        .join("")}</select></label>
    </div>
    ${who}
    <p class="hint">${esc(T.auto_absence_hint)}</p>
    ${whereabouts(hass, watch, saved, people, T)
      .map((line) => `<p class="hint" data-auto-people>${esc(line)}</p>`)
      .join("")}`;
}

export function bindWatch(sec, hass, watch, render) {
  sec.querySelector("[data-auto-zone]")?.addEventListener("change", (x) => {
    watch.zone = x.target.value;
    render();
  });
  sec.querySelector("[data-auto-delay]")?.addEventListener("change", (x) => (watch.delay = Number(x.target.value)));
  sec.querySelectorAll("[data-auto-person]").forEach((b) =>
    b.addEventListener("click", () => {
      const id = b.dataset.autoPerson;
      const all = everyone(hass);
      const now = watch.people.length ? watch.people : all;
      const next = now.includes(id) ? now.filter((x) => x !== id) : [...now, id];
      // someone has to count
      if (!next.length) return;
      watch.people = all.every((x) => next.includes(x)) ? [] : next;
      render();
    }),
  );
}

/** What an agenda does when everyone has left, as its settings edit it. */
export const formAgendaWatch = (settings, shared) => ({
  mode: settings.auto_absence ? "own" : settings.auto_absence === false ? "never" : "house",
  watch: formWatch(structuredClone(settings.auto_absence || shared?.auto_absence || {})),
});

export const storedAgendaWatch = ({ mode, watch }) =>
  mode === "own" ? storedWatch(watch) : mode === "never" ? false : null;

export function agendaWatchFields(hass, { mode, watch }, { agenda, shared, T }) {
  const house = shared?.auto_absence;
  const common = house ? `${friendlyName(hass, house.zone)}, ${delayText(house.delay)}` : T.auto_absence_off;
  const modes = [
    ["house", T.auto_absence_house(common)],
    ["own", T.auto_absence_own],
    ["never", T.auto_absence_never],
  ];
  return `<label class="fld"><span>${esc(T.auto_absence_agenda)}</span><select class="inp" data-auto-mode>${modes
    .map(([v, text]) => `<option value="${v}" ${v === mode ? "selected" : ""}>${esc(text)}</option>`)
    .join("")}</select></label>
    ${mode === "own" ? watchFields(hass, watch, { saved: agenda.settings.auto_absence, people: agenda.people, T }) : ""}`;
}

export function bindAgendaWatch(sec, hass, model, render) {
  sec.querySelector("[data-auto-mode]")?.addEventListener("change", (x) => {
    model.mode = x.target.value;
    render();
  });
  bindWatch(sec, hass, model.watch, render);
}

/** The agendas away on their own, each with a button to end it for those who may. */
export function ownAwayHtml(agendas, T, allowed) {
  const names = agendas.map((a) =>
    allowed
      ? `<button class="btn sm" data-absence-stop="${esc(a.entry_id)}" title="${esc(T.absence_stop)}">${esc(a.name)} <ha-icon icon="mdi:close" style="--mdc-icon-size: 15px"></ha-icon></button>`
      : `<b>${esc(a.name)}</b>`,
  );
  return `<ha-icon icon="mdi:home-export-outline"></ha-icon><span>${esc(T.absence_own)}</span>${names.join("")}`;
}
