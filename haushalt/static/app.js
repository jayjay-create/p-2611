// Draws what the server sends. No date, colour or label is computed here.
const KINDS = {
  maintenance: { name: "Wartung", lead: 7 },
  inspection: { name: "Prüftermin", lead: 28 },
  cancellation: { name: "Kündigungsfrist", lead: 42 },
};
const UNITS = { days: "Tage", weeks: "Wochen", months: "Monate", years: "Jahre" };
// How many day columns an entry takes: its own day and the room for its name.
const SPAN = 6;
const COLUMNS = 31;
const POLL_MS = 60000;

const $ = (selector) => document.querySelector(selector);
const form = $("#form");
const panel = $("#panel");

let shown = null; // the entry in the panel: { item } or { item: null } for a new one
let asked = 0;
let drawn = 0;
let previewTimer = 0;

function element(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

/** The install's secret, which the double-click link carries after "#". */
function secret() {
  return location.hash.slice(1);
}

/** Without the secret the page holds no data and only says how to get it. */
function lock(locked) {
  $("#locked").hidden = !locked;
  $("#add").hidden = locked;
  if (!locked) return;
  close();
  for (const id of ["#tiles", "#planner", "#earlier ul", "#beyond ul", "#done ul", "#problems"]) {
    $(id).replaceChildren();
  }
  $("#main").hidden = true;
  $("#empty").hidden = true;
}

async function call(method, path, body) {
  const headers = { "X-Haushalt-Token": secret() };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers["X-Haushalt"] = "1";
  }
  const response = await fetch(path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const answer = await response.json();
  if (response.status === 401) lock(true);
  if (!response.ok) throw Object.assign(new Error(answer.message), answer);
  return answer;
}

/** Fetches a wall and draws it, unless a younger one is drawn already. */
async function wall(method = "GET", path = "/api/wall", body = undefined) {
  asked += 1;
  const turn = asked;
  const answer = await call(method, path, body);
  if (turn > drawn) {
    drawn = turn;
    render(answer);
  }
}

async function refresh() {
  try {
    await wall();
  } catch (error) {
    if (!$("#locked").hidden) return; // the page says by itself how to open it
    const text =
      error.message === "Failed to fetch" ? "Der Dienst antwortet nicht." : error.message;
    $("#problems").replaceChildren(element("p", {}, text));
  }
}

/** A list below or above the planner, hidden while it is empty. */
function listed(id, items) {
  $(id).hidden = items.length === 0;
  $(`${id} ul`).replaceChildren(
    ...items.map((item) => {
      const button = opener(item, `entry ${item.tone} ${item.kind}`);
      button.append(element("span", {}, `${item.due_text} ${item.title} – ${item.label}`));
      return element("li", {}, button);
    }),
  );
}

function render(data) {
  lock(false);
  $("#problems").replaceChildren(...data.problems.map((p) => element("p", {}, p.text)));
  $("#empty").hidden = !data.empty;
  $("#main").hidden = data.empty;
  const open = [...data.earlier, ...data.months.flatMap((month) => month.items), ...data.beyond];
  $("#tiles").replaceChildren(...open.slice(0, 4).map(tile));

  const head = element("div", { class: "days" });
  for (let day = 1; day <= COLUMNS; day += 1) head.append(element("span", {}, String(day)));
  $("#planner").replaceChildren(
    element("div", { class: "row head" }, element("span"), head, element("span")),
    ...data.months.map(monthRow),
  );

  listed("#earlier", data.earlier);
  listed("#beyond", data.beyond);
  listed("#done", data.done);
  notice([...open, ...data.done]);
}

function opener(item, classes) {
  const button = element("button", {
    type: "button",
    class: classes,
    "aria-label": `${item.title}, ${item.due_text}, ${item.label}`,
    title: `${item.title} – ${item.due_text}, ${item.label}`,
  });
  button.addEventListener("click", () => open(item));
  return button;
}

function tile(item) {
  const button = opener(item, `tile ${item.tone} ${item.kind}`);
  button.append(
    element("span", { class: "count" }, item.label),
    element("span", { class: "name" }, item.title),
  );
  return element("li", {}, button);
}

function monthRow(month) {
  const days = element("div", { class: "days" });
  if (month.today !== null) {
    const line = element("span", { class: "today" });
    line.style.left = `${((month.today - 0.5) / COLUMNS) * 100}%`;
    days.append(line);
  }
  const lanes = []; // the taken column ranges of each line of the row
  for (const item of month.items) {
    const flip = item.day + SPAN - 1 > COLUMNS;
    const first = flip ? item.day - SPAN + 1 : item.day;
    const last = first + SPAN - 1;
    let lane = lanes.findIndex((taken) => taken.every(([a, b]) => last < a || first > b));
    if (lane === -1) lane = lanes.push([]) - 1;
    lanes[lane].push([first, last]);
    const button = opener(item, `entry ${item.tone} ${item.kind}${flip ? " flip" : ""}`);
    button.style.gridColumn = `${first} / ${last + 1}`;
    button.style.gridRow = String(lane + 1);
    button.append(
      element("span", { class: "day" }, String(item.day)),
      element("span", { class: "name" }, item.title),
    );
    days.append(button);
  }
  const count = month.items.length;
  return element(
    "div",
    { class: "row month" },
    element("span", { class: "label" }, month.label),
    days,
    element("span", { class: count >= 3 ? "total many" : "total" }, count ? String(count) : ""),
  );
}

// ---- the panel

function field(name) {
  return form.elements.namedItem(name);
}

function setKind(kind) {
  const contract = kind === "cancellation";
  for (const node of form.querySelectorAll(".contract")) node.hidden = !contract;
  for (const node of form.querySelectorAll(".recurring")) node.hidden = contract;
  field("lead_days").placeholder = String(KINDS[kind].lead);
}

function clearErrors() {
  for (const node of form.querySelectorAll(".error")) node.textContent = "";
  $("#panel-message").textContent = "";
}

function show(item) {
  shown = { item };
  form.reset();
  clearErrors();
  $("#preview").textContent = "";
  $("#reopen").hidden = true;
  panel.hidden = false;
  panel.className = item ? `${item.tone} ${item.kind}` : "new";
  $("#about").hidden = !item;
  form.querySelector(".only-new").hidden = Boolean(item);
  $("#tick").hidden = !item?.can.includes("tick");
  $("#cancel").hidden = !item?.can.includes("cancel");
  $("#delete").hidden = !item?.can.includes("delete");
  for (const button of form.querySelectorAll("button")) button.disabled = false;
}

function openNew() {
  show(null);
  field("every_n").value = "1";
  field("every_unit").value = "years";
  field("notice_unit").value = "months";
  field("renewal_unit").value = "months";
  setKind(field("kind").value);
  field("title").focus();
}

async function open(item) {
  show(item);
  $("#panel-name").textContent = item.title;
  $("#panel-kind").textContent = KINDS[item.kind].name;
  $("#panel-when").textContent = `${item.label} · ${item.due_text}`;
  setKind(item.kind);
  const turn = shown;
  form.hidden = true;
  try {
    const draft = await call("GET", `/api/entries/${item.ref.entry}`);
    if (shown !== turn) return;
    fill(draft);
    field("title").focus();
  } catch (error) {
    if (shown === turn) $("#panel-message").textContent = error.message;
  } finally {
    if (shown === turn) form.hidden = false;
  }
}

function fill(draft) {
  field("kind").value = draft.kind;
  field("title").value = draft.title;
  field("note").value = draft.note;
  field("lead_days").value = draft.lead_days;
  if (draft.kind === "cancellation") {
    field("contract_end").value = draft.contract_end;
    field("notice_n").value = draft.notice.n;
    field("notice_unit").value = draft.notice.unit;
    field("renewal_n").value = draft.renewal?.n ?? "";
    field("renewal_unit").value = draft.renewal?.unit ?? "months";
    $("#reopen").hidden = !draft.ticked;
    $("#reopen span").textContent = `Letztes Abhaken zurücknehmen (Laufzeit bis ${draft.ticked})`;
  } else {
    field("first_due").value = draft.first_due;
    field("every_n").value = draft.every.n;
    field("every_unit").value = draft.every.unit;
    field("mode").value = draft.mode;
  }
}

function close() {
  shown = null;
  panel.hidden = true;
  form.hidden = false;
}

/** Says so where the entry in the panel was ticked or removed elsewhere meanwhile. */
function notice(all) {
  const item = shown?.item;
  if (!item) return;
  const same = (other) => other.ref.entry === item.ref.entry && other.ref.key === item.ref.key;
  if (all.some(same)) return;
  $("#panel-message").textContent =
    "Dieser Termin wurde inzwischen abgehakt, geändert oder gelöscht. Bitte neu öffnen.";
  for (const id of ["#tick", "#save", "#cancel"]) $(id).disabled = true;
}

/** A whole number as one, everything else as typed, for the server to refuse. */
function number(text) {
  const trimmed = text.trim();
  return /^\d+$/.test(trimmed) ? Number(trimmed) : trimmed;
}

function period(name) {
  return { n: number(field(`${name}_n`).value), unit: field(`${name}_unit`).value };
}

function read() {
  const kind = field("kind").value;
  const lead = number(field("lead_days").value);
  const draft = {
    kind,
    title: field("title").value,
    note: field("note").value,
    lead_days: lead === "" ? null : lead,
  };
  if (kind === "cancellation") {
    draft.contract_end = field("contract_end").value;
    draft.notice = period("notice");
    draft.renewal = field("renewal_n").value.trim() ? period("renewal") : null;
    draft.reopen = field("reopen").checked;
  } else {
    draft.first_due = field("first_due").value;
    draft.every = period("every");
    draft.mode = field("mode").value;
  }
  return draft;
}

/** One write at a time, so that a double click adds nothing twice. */
async function act(method, path, body) {
  clearErrors();
  const turn = shown;
  const buttons = [...form.querySelectorAll("button:not(:disabled)")];
  for (const button of buttons) button.disabled = true;
  try {
    await wall(method, path, body);
    if (shown === turn) close();
  } catch (error) {
    if (shown !== turn) return;
    const place = error.field && form.querySelector(`.error[data-field="${error.field}"]`);
    if (place && !place.closest("[hidden]")) place.textContent = error.message;
    else $("#panel-message").textContent = error.message;
    for (const button of buttons) button.disabled = false;
  }
}

async function preview() {
  if (!shown || shown.item) return;
  const turn = shown;
  const draft = read();
  draft.title ||= "…";
  let text = "";
  try {
    const answer = await call("POST", "/api/preview", draft);
    text = `${answer.title}: ${answer.dates.join(" · ")}`;
  } catch {
    // Half-typed input: the message comes when saving.
  }
  if (shown === turn) $("#preview").textContent = text;
}

for (const select of form.querySelectorAll('select[name$="_unit"]')) {
  for (const [value, name] of Object.entries(UNITS))
    select.append(element("option", { value }, name));
}

form.addEventListener("input", () => {
  if (!shown?.item) setKind(field("kind").value);
  clearTimeout(previewTimer);
  previewTimer = setTimeout(preview, 250);
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  const item = shown.item;
  if (item) act("PUT", `/api/entries/${item.ref.entry}`, read());
  else act("POST", "/api/entries", read());
});
$("#tick").addEventListener("click", () => act("POST", "/api/tick", shown.item.ref));
$("#cancel").addEventListener("click", () => {
  if (confirm(`„${shown.item.title}“ als gekündigt beenden? Der Eintrag verschwindet vom Plan.`))
    act("POST", `/api/entries/${shown.item.ref.entry}/cancel`);
});
$("#delete").addEventListener("click", () => {
  if (confirm(`„${shown.item.title}“ mit seinen Erinnerungen löschen?`))
    act("DELETE", `/api/entries/${shown.item.ref.entry}`);
});
$("#close").addEventListener("click", close);
$("#add").addEventListener("click", openNew);
$("#add-first").addEventListener("click", openNew);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") close();
});
window.addEventListener("focus", refresh);
window.addEventListener("hashchange", refresh);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});
setInterval(refresh, POLL_MS);
refresh();
