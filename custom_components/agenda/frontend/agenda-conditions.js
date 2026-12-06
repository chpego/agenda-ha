// Entity conditions, of an event or of a whole agenda: the rows of the form, and what is stored.

const V = new URL(import.meta.url).search;
const { esc, friendlyName } = await import(`./agenda-lib.js${V}`);

/** Stored conditions as the form edits them: an operator and a value. */
export const formConditions = (list) =>
  (list || []).map((c) => {
    const op = c.above != null ? "above" : c.below != null ? "below" : c.not ? "not" : "is";
    return { entity_id: c.entity_id, op, value: String(c.above ?? c.below ?? c.state ?? "") };
  });

/** The rows of the form as the server stores them, those left half filled dropped. */
export const storedConditions = (list) =>
  list
    .filter((c) => c.entity_id && c.value !== "")
    .map((c) =>
      c.op === "above" || c.op === "below"
        ? { entity_id: c.entity_id, [c.op]: Number(c.value) }
        : { entity_id: c.entity_id, state: c.value, not: c.op === "not" },
    )
    .filter((c) => c.state != null || Number.isFinite(c.above ?? c.below));

/** Writes conditions and conditions_match into out; "all" is the default, written only
 * otherwise so that older versions still read it. */
export function putConditions(out, model) {
  out.conditions = storedConditions(model.conditions);
  if (out.conditions.length > 1 && model.conditions_match === "any") out.conditions_match = "any";
  else delete out.conditions_match;
  return out;
}

// two editors may share a page: their lists of entities and states keep apart
let seq = 0;

/** The rows of model.conditions in sec, with all or any once there are two. onRender gets
 * the number of rows after each change. */
export function conditionsEditor(sec, { hass, T, model, hint, onRender }) {
  const uid = `agenda-cond-${++seq}`;
  model.conditions_match = model.conditions_match || "all";
  const render = () => {
    const rows = model.conditions
      .map((c, i) => {
        const current = hass.states[c.entity_id];
        const states = new Set(
          [current?.state, ...(current?.attributes?.options || []), "on", "off", "home", "not_home"].filter(Boolean),
        );
        return `<div class="row tight cond" data-cond="${i}">
          <input class="inp grow" list="${uid}-entities" data-c="entity_id" value="${esc(c.entity_id || "")}" placeholder="${esc(T.cond_entity)}">
          <select class="inp" data-c="op">${[
            ["is", T.cond_is],
            ["not", T.cond_is_not],
            ["above", T.cond_above],
            ["below", T.cond_below],
          ]
            .map(([v, text]) => `<option value="${v}" ${c.op === v ? "selected" : ""}>${esc(text)}</option>`)
            .join("")}</select>
          ${
            c.op === "above" || c.op === "below"
              ? `<input class="inp num" type="number" step="any" data-c="value" value="${esc(c.value)}">`
              : `<input class="inp" list="${uid}-states-${i}" data-c="value" value="${esc(c.value)}" placeholder="${esc(T.state)}">`
          }
          <datalist id="${uid}-states-${i}">${[...states].map((s) => `<option value="${esc(s)}"></option>`).join("")}</datalist>
          <button class="ic" data-cond-rm="${i}" title="${esc(T.delete)}"><ha-icon icon="mdi:close"></ha-icon></button>
        </div>`;
      })
      .join("");
    const entities = Object.keys(hass.states).sort();
    const match =
      model.conditions.length > 1
        ? `<select class="inp" data-cmatch>${["all", "any"]
            .map(
              (v) =>
                `<option value="${v}" ${model.conditions_match === v ? "selected" : ""}>${esc(v === "all" ? T.cond_all : T.cond_any)}</option>`,
            )
            .join("")}</select>`
        : "";
    sec.innerHTML = `${hint}${match}${rows}
      <datalist id="${uid}-entities">${entities.map((e) => `<option value="${esc(e)}">${esc(friendlyName(hass, e))}</option>`).join("")}</datalist>
      <button class="btn flat" data-cond-add><ha-icon icon="mdi:plus"></ha-icon>${esc(T.add_condition)}</button>`;
    sec.querySelectorAll("[data-cond]").forEach((row) => {
      const i = Number(row.dataset.cond);
      row.querySelectorAll("[data-c]").forEach((inp) =>
        inp.addEventListener("change", () => {
          const key = inp.dataset.c;
          model.conditions[i][key] = inp.value.trim();
          // a number or a state: the value field changes with the operator
          if (key === "entity_id" || key === "op") render();
        }),
      );
    });
    sec.querySelector("[data-cmatch]")?.addEventListener("change", (x) => (model.conditions_match = x.target.value));
    sec.querySelectorAll("[data-cond-rm]").forEach((b) =>
      b.addEventListener("click", () => {
        model.conditions.splice(Number(b.dataset.condRm), 1);
        render();
      }),
    );
    sec.querySelector("[data-cond-add]").addEventListener("click", () => {
      model.conditions.push({ entity_id: "", op: "is", value: "" });
      render();
    });
    onRender?.(model.conditions.length);
  };
  render();
}
