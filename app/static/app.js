"use strict";
const $ = (sel) => document.querySelector(sel);
const state = { meters: [], meterId: null, today: "", year: null, readings: [], stats: null, editId: null };

const fmt = (v, digits = 0) => v.toLocaleString("de-DE", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const num = (v) => v.toLocaleString("de-DE", { maximumFractionDigits: 3 });
const eur = (v) => v.toLocaleString("de-DE", { style: "currency", currency: "EUR" });
const day = (iso) => iso.split("-").reverse().join(".");
const meter = () => state.meters.find((m) => m.id === state.meterId);

// "12.345,6" und "12345.6" verstehen
function parseInput(text) {
  let s = text.trim().replace(/\s/g, "");
  if (!s) return "";
  if (s.includes(",")) s = s.replace(/\./g, "").replace(",", ".");
  return Number.isFinite(Number(s)) ? Number(s) : text;
}

function toast(message) {
  if ($("#entry-dialog").open) {
    $("#entry-error").textContent = message;
    $("#entry-error").hidden = false;
    return;
  }
  const t = $("#toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 4000);
}

async function api(path, method = "GET", body) {
  const res = await fetch(path, {
    method,
    headers: { "X-Requested-With": "app", ...(body && { "Content-Type": "application/json" }) },
    body: body && JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.error || `Fehler ${res.status}`), { confirm: data.confirm });
  return data;
}

// Fängt Fehler aus Event-Handlern ab und zeigt sie an
const safe = (fn) => async (event) => {
  try { await fn(event); } catch (e) { toast(e.message); }
};

function node(tag, props = {}, ...children) {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...children);
  return n;
}

function table(element, head, rows) {
  element.replaceChildren(
    node("thead", {}, node("tr", {}, ...head.map((h) => node("th", {}, h)))),
    node("tbody", {}, ...rows.map((r) => node("tr", {}, ...r.map((c) => node("td", {}, c))))),
  );
}

const button = (label, onClick, title) =>
  node("button", { type: "button", className: "small-btn", title: title || label, onclick: safe(onClick) }, label);

// ---------- Laden ----------
async function loadMeters(selectId) {
  const data = await api("api/meters");
  state.meters = data.meters;
  state.today = data.today;
  const wanted = selectId || Number(localStorage.getItem("meter"));
  state.meterId = (data.meters.find((m) => m.id === wanted) || data.meters[0])?.id ?? null;
  const select = $("#meter");
  select.replaceChildren(...data.meters.map((m) => node("option", { value: m.id }, m.name)));
  select.value = state.meterId;
  select.hidden = data.meters.length < 2;
  await loadMeter();
}

async function loadMeter() {
  if (!state.meterId) return;
  localStorage.setItem("meter", state.meterId);
  state.year = null;
  resetEntry();
  const form = $("#meter-form");
  for (const key of ["name", "number", "unit", "kind"]) form.elements[key].value = meter()[key];
  $("#export").href = `api/meters/${state.meterId}/export.csv`;
  $("#import-preview").replaceChildren();
  $("#import-file").value = "";
  await refresh();
}

async function refresh() {
  const id = state.meterId;
  const [readings, stats, tariffs] = await Promise.all([
    api(`api/meters/${id}/readings`),
    api(`api/meters/${id}/stats${state.year ? `?year=${state.year}` : ""}`),
    api(`api/meters/${id}/tariffs`),
  ]);
  if (id !== state.meterId) return;
  state.readings = readings;
  state.stats = stats;
  state.year = stats.current.year;
  renderOverview();
  renderReadings();
  renderTariffs(tariffs);
}

// ---------- Übersicht ----------
function tile(label, value, sub, valueClass) {
  return node("div", { className: "stat" },
    node("div", { className: "label" }, label),
    node("div", { className: `value ${valueClass || ""}` }, value),
    node("div", { className: "sub" }, sub || ""));
}

function renderOverview() {
  const { current: cur, previous: prev, years } = state.stats;
  const unit = meter().unit;
  const feedIn = meter().kind === "einspeisung";
  const word = feedIn ? "Einspeisung" : "Verbrauch";

  $("#year").replaceChildren(...years.map((y) => node("option", { value: y }, String(y))));
  $("#year").value = state.year;

  const last = state.readings[0];
  let lastText = "Noch keine Ablesungen – Import unter Einstellungen.";
  if (last) {
    const age = Math.round((Date.parse(state.today) - Date.parse(last.date)) / 864e5);
    lastText = `Zuletzt: ${num(last.value)} ${unit} am ${day(last.date)}` +
      (age > 14 ? ` – seit ${age} Tagen nicht abgelesen` : "");
  }
  $("#last-info").textContent = lastText;
  $("#entry-last").textContent = lastText;

  $("#hero-label").textContent = cur.is_forecast ? `Hochrechnung ${cur.year}` : `${word} ${cur.year}`;
  $("#hero-value").textContent = cur.total === null ? "–" : `${fmt(cur.total)} ${unit}`;
  const chip = $("#hero-delta");
  chip.hidden = !(cur.total !== null && cur.complete && prev.complete && prev.total > 0);
  if (!chip.hidden) {
    const pct = (cur.total / prev.total - 1) * 100;
    const same = Math.abs(pct) < 0.05;
    chip.textContent = same ? `wie ${prev.year}` : `${pct > 0 ? "▲ +" : "▼ "}${fmt(pct, 1)} % zu ${prev.year}`;
    chip.className = `chip ${same ? "" : (pct > 0) !== feedIn ? "bad" : "good"}`;
  }
  const measured = cur.actual || 0;
  $("#hero-bar").style.width = `${cur.total > 0 ? Math.min(100, (measured / cur.total) * 100) : 0}%`;
  $(".progress").classList.toggle("forecast", cur.is_forecast);
  let progress = cur.total === null ? "Mindestens zwei Ablesungen nötig." : "";
  if (cur.total !== null) {
    progress = cur.actual === null ? "noch nichts gemessen" : `${fmt(cur.actual)} ${unit} gemessen`;
    if (cur.is_forecast) progress += ` · ${fmt(cur.total - measured)} ${unit} Prognose`;
    else if (!cur.complete) progress += " · unvollständige Daten";
  }
  $("#hero-progress").textContent = progress;

  const tiles = [
    tile(`Jahr ${prev.year}`, prev.total === null ? "–" : `${fmt(prev.total)} ${unit}`,
      prev.total !== null && !prev.complete ? "unvollständig" : ""),
    tile("Ø je Tag", cur.total === null ? "–" : `${fmt(cur.total / cur.months.reduce((n, m) => n + m.days, 0), 1)} ${unit}`),
  ];
  if (cur.cost !== null) {
    tiles.push(tile(feedIn ? "Vergütung" : "Kosten", eur(cur.cost)));
    if (cur.payment > 0 && !feedIn) {
      const diff = cur.cost - cur.payment;
      tiles.push(tile(diff > 0 ? "Nachzahlung" : "Guthaben", eur(Math.abs(diff)), "", diff > 0 ? "bad" : "good"));
    }
  }
  $("#tiles").replaceChildren(...tiles);

  const m = cur.method;
  $("#method").textContent = !m ? "" : m.seasonal_days
    ? `Prognose nach Vorjahresverlauf (Faktor ${fmt(m.factor, 2)})`
    : `Prognose mit Ø ${fmt(m.average_per_day, 1)} ${unit}/Tag`;

  $("#monthly-title").textContent = `${word} je Monat (${unit})`;
  $("#cumulative-title").textContent = `${word} aufsummiert (${unit})`;
  for (const legend of document.querySelectorAll(".legend")) {
    legend.replaceChildren(
      node("span", { className: "prev" }, String(prev.year)),
      node("span", {}, String(cur.year)),
      ...(cur.is_forecast ? [node("span", { className: "fcst" }, "Prognose")] : []));
  }
  renderCharts();

  const value = (m) => (m.days ? fmt((m.actual || 0) + (m.forecast || 0)) : "–");
  table($("#month-table"), ["Monat", `${prev.year}`, `${cur.year}`, "davon Prognose", "Kosten"],
    cur.months.map((mo, i) => [Charts.MONTHS[i], value(prev.months[i]), value(mo),
      mo.forecast ? fmt(mo.forecast) : "–", cur.cost !== null && mo.days ? eur(mo.cost) : "–"]));
}

function renderCharts() {
  if (!state.stats || $("#overview").hidden) return;
  $("#tooltip").hidden = true;
  const { current: cur, previous: prev } = state.stats;
  const unit = meter().unit;
  const show = (v) => (v === null ? "–" : `${fmt(v)} ${unit}`);
  const total = (m) => (m.days ? (m.actual || 0) + (m.forecast || 0) : null);
  const partial = (m) => (m.days && m.days < m.days_in_month ? ` (${m.days} Tage)` : "");

  Charts.monthly($("#monthly"), cur.months, prev.months, (i) => {
    const m = cur.months[i];
    return `${Charts.MONTHS[i]}\n${prev.year}: ${show(total(prev.months[i]))}${partial(prev.months[i])}\n` +
      `${cur.year}: ${show(total(m))}${partial(m)}` + (m.forecast ? `\ndavon Prognose: ${show(m.forecast)}` : "");
  });
  Charts.cumulative($("#cumulative"), cur.months, prev.months, (i, a, b) =>
    `bis Ende ${Charts.MONTHS[i]}\n${prev.year}: ${show(b)}\n${cur.year}: ${show(a)}` +
    (cur.months.slice(0, i + 1).some((m) => m.forecast) ? " (mit Prognose)" : ""));
}

// ---------- Ablesungen ----------
function resetEntry() {
  const form = $("#entry");
  form.reset();
  state.editId = null;
  form.elements.date.value = state.today;
  $("#replace-fields").hidden = true;
  $("#entry-error").hidden = true;
  $("#entry-title").textContent = "Neue Ablesung";
}

function editReading(r) {
  const f = $("#entry").elements;
  resetEntry();
  state.editId = r.id;
  f.date.value = r.date;
  f.value.value = String(r.value).replace(".", ",");
  f.note.value = r.note;
  f.replaced.checked = r.old_end !== null;
  f.old_end.value = r.old_end === null ? "" : String(r.old_end).replace(".", ",");
  f.new_start.value = String(r.new_start ?? 0).replace(".", ",");
  $("#replace-fields").hidden = r.old_end === null;
  $("#entry-title").textContent = `Ablesung vom ${day(r.date)} bearbeiten`;
  $("#entry-dialog").showModal();
}

function renderReadings() {
  const unit = meter().unit;
  table($("#reading-table"), ["Datum", `Stand (${unit})`, "Verbrauch", "Tage", "Ø/Tag", "Notiz", ""],
    state.readings.map((r) => [
      day(r.date), num(r.value), r.used === undefined ? "–" : num(r.used), String(r.days ?? "–"),
      r.per_day === undefined ? "–" : fmt(r.per_day, 2),
      [r.old_end !== null ? "Zählerwechsel" : "", r.note].filter(Boolean).join(" · "),
      node("span", {}, button("✎", () => editReading(r), "Bearbeiten"), " ",
        button("✕", async () => {
          if (!confirm(`Ablesung vom ${day(r.date)} löschen?`)) return;
          await api(`api/readings/${r.id}`, "DELETE");
          resetEntry();
          await refresh();
        }, "Löschen")),
    ]));
}

// ---------- Einstellungen ----------
function renderTariffs(tariffs) {
  table($("#tariff-table"), ["Gültig ab", "ct/Einheit", "Grundpreis", "Abschlag", ""],
    tariffs.map((t) => [day(t.valid_from), num(t.price_ct), eur(t.base_eur), eur(t.payment_eur),
      button("✕", async () => {
        if (!confirm(`Tarif ab ${day(t.valid_from)} löschen?`)) return;
        await api(`api/tariffs/${t.id}`, "DELETE");
        await refresh();
      }, "Löschen")]));
}

function showTab(name) {
  for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== name;
  for (const b of document.querySelectorAll("nav button")) b.classList.toggle("active", b.dataset.tab === name);
  document.body.classList.toggle("fit", name === "overview");
  renderCharts();
}

const formData = (form, numeric) => {
  const data = Object.fromEntries(new FormData(form));
  for (const key of numeric) data[key] = parseInput(data[key] ?? "");
  return data;
};

// ---------- Ereignisse ----------
for (const b of document.querySelectorAll("nav button")) b.onclick = () => showTab(b.dataset.tab);
$("#meter").onchange = safe(async (e) => { state.meterId = Number(e.target.value); await loadMeter(); });
$("#year").onchange = safe(async (e) => { state.year = Number(e.target.value); await refresh(); });
$("#cancel-edit").onclick = () => $("#entry-dialog").close();
for (const b of document.querySelectorAll(".add-btn")) {
  b.onclick = () => { resetEntry(); $("#entry-dialog").showModal(); };
}
$("#entry").elements.replaced.onchange = (e) => { $("#replace-fields").hidden = !e.target.checked; };

$("#entry").onsubmit = safe(async (e) => {
  e.preventDefault();
  $("#entry-error").hidden = true;
  const data = formData(e.target, ["value", "old_end", "new_start"]);
  if (!e.target.elements.replaced.checked) data.old_end = data.new_start = "";
  else if (data.old_end === "") return toast("Bitte den Endstand des alten Zählers angeben.");
  const path = state.editId ? `api/readings/${state.editId}` : `api/meters/${state.meterId}/readings`;
  const method = state.editId ? "PUT" : "POST";
  try {
    await api(path, method, data);
  } catch (err) {
    if (!err.confirm) throw err;
    if (!confirm(`${err.message}\n\nTrotzdem speichern?`)) return;
    await api(path, method, { ...data, force: true });
  }
  $("#entry-dialog").close();
  resetEntry();
  await refresh();
  toast("Gespeichert");
});

$("#tariff").onsubmit = safe(async (e) => {
  e.preventDefault();
  await api(`api/meters/${state.meterId}/tariffs`, "POST", formData(e.target, ["price_ct", "base_eur", "payment_eur"]));
  e.target.reset();
  await refresh();
  toast("Tarif gespeichert");
});

const meterData = () => Object.fromEntries(new FormData($("#meter-form")));
$("#meter-form").onsubmit = safe(async (e) => {
  e.preventDefault();
  await api(`api/meters/${state.meterId}`, "PUT", meterData());
  await loadMeters(state.meterId);
  toast("Gespeichert");
});
$("#meter-new").onclick = safe(async () => {
  if (!$("#meter-form").reportValidity()) return;
  const data = meterData();
  if (state.meters.some((m) => m.name === data.name.trim())) return toast("Bitte zuerst einen neuen Namen eintragen.");
  const { id } = await api("api/meters", "POST", data);
  await loadMeters(id);
  toast("Zähler angelegt");
});
$("#meter-delete").onclick = safe(async () => {
  if (state.meters.length < 2) return toast("Der letzte Zähler kann nicht gelöscht werden.");
  if (!confirm(`Zähler „${meter().name}“ mit allen Ablesungen und Tarifen löschen?`)) return;
  await api(`api/meters/${state.meterId}`, "DELETE");
  localStorage.removeItem("meter");
  await loadMeters();
});

$("#import-file").onchange = safe(async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const buffer = await file.arrayBuffer();
  let payload;
  if (/\.xlsx$/i.test(file.name)) {
    let binary = "";
    for (const byte of new Uint8Array(buffer)) binary += String.fromCharCode(byte);
    payload = { xlsx: btoa(binary) };
  } else {
    try {
      payload = { csv: new TextDecoder("utf-8", { fatal: true }).decode(buffer) };
    } catch {
      payload = { csv: new TextDecoder("windows-1252").decode(buffer) };
    }
  }
  const meterId = state.meterId;
  const url = `api/meters/${meterId}/import`;
  const r = await api(url, "POST", { ...payload, dry_run: true });
  const lines = [`${r.count} neue Ablesungen, ${r.skipped} schon vorhanden, ${r.error_count} fehlerhafte Zeilen.`,
    ...r.preview.map((p) => `${day(p.date)}: ${num(p.value)}`), ...r.errors];
  if (r.decreasing) lines.push(`Achtung: ${r.decreasing}-mal sinkt der Zählerstand – bitte prüfen.`);
  const box = $("#import-preview");
  box.replaceChildren(...lines.map((l) => node("div", { className: "small" }, l)));
  if (r.count) {
    box.append(node("button", {
      type: "button", className: "primary",
      onclick: safe(async (ev) => {
        ev.target.disabled = true;
        const done = await api(url, "POST", payload);
        box.replaceChildren(`${done.count} Ablesungen importiert.`);
        await refresh();
      }),
    }, `${r.count} Ablesungen importieren`));
  }
});

for (const b of document.querySelectorAll(".chart-switch button")) {
  b.onclick = () => {
    $(".charts").dataset.show = b.dataset.chart;
    for (const other of document.querySelectorAll(".chart-switch button")) other.classList.toggle("active", other === b);
  };
}

// Neu zeichnen, sobald sich die Größe eines Diagramms ändert (Drehen, Umschalten, Zählerwechsel-Felder)
let resizeFrame;
const observer = new ResizeObserver(() => {
  cancelAnimationFrame(resizeFrame);
  resizeFrame = requestAnimationFrame(renderCharts);
});
observer.observe($("#monthly"));
observer.observe($("#cumulative"));

safe(() => loadMeters())();
