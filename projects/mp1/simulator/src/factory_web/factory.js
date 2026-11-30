
import { drawMachine } from "./machines.js";

const byId = (id) => document.getElementById(id);
const fields = [
  ["temperature", "Température", "°C", -50, 300],
  ["vibration", "Vibrations", "mm/s", 0, 100],
  ["speed", "Vitesse", "tr/min", 0, 20000],
  ["current", "Courant", "A", 0, 1000],
  ["pressure", "Pression", "bar", 0, 100],
  ["power", "Puissance", "kW", 0, 1000],
  ["frequency", "Fréquence", "Hz", 0, 400],
];
const types = { motor: "Moteur", pump: "Pompe", compressor: "Compresseur", conveyor: "Convoyeur" };
const states = { RUNNING: "En marche", IDLE: "Au repos", STOPPED: "À l’arrêt", FAULT: "En défaut" };
const number = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });
const time = new Intl.DateTimeFormat("fr-FR", { timeStyle: "medium" });
const form = byId("controls");
const machineViews = new Map();
const drafts = new Map();
let snapshot;
let selected;
const requestedMachine = new URLSearchParams(window.location.search).get("machine");
let mutating = false;
let refreshing = false;
let revision = 0;

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  if (className) item.className = className;
  return item;
}

async function api(path = "", body) {
  const response = await fetch("/api/factory" + path, {
    method: body ? "PUT" : "GET",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
    signal: AbortSignal.timeout(6000),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Les réglages saisis sont invalides.");
  return data;
}

function notice(text, isError = false) {
  const banner = byId("notice");
  banner.textContent = text;
  banner.hidden = !text;
  banner.dataset.error = String(isError);
}

function renderConnection() {
  const connected = Boolean(snapshot?.broker_connected);
  const streaming = Boolean(snapshot?.streaming);
  const indicator = byId("connection");
  indicator.textContent = connected ? "MQTT connecté" : "MQTT indisponible";
  indicator.dataset.state = connected ? "ready" : "offline";
  byId("stream-state").textContent = streaming ? (connected ? "Flux en direct" : "Flux en attente") : "Flux arrêté";
  byId("stream").textContent = streaming ? "Arrêter le flux" : "Démarrer le flux";
  byId("stream").disabled = mutating || (!connected && !streaming);
  byId("publish").disabled = mutating || !connected;
}

function createPark(machines) {
  const groups = new Map();
  for (const machine of machines) {
    if (!groups.has(machine.zone)) groups.set(machine.zone, []);
    groups.get(machine.zone).push(machine);
  }
  const view = document.createDocumentFragment();
  for (const [zone, machinesInZone] of groups) {
    const row = element("section", "", "zone");
    const heading = element("div", "", "zone-heading");
    heading.append(element("h3", "Zone " + zone), element("span", "Fog " + zone));
    const rack = element("div", "", "rack");
    for (const machine of machinesInZone) {
      const tile = element("button", "", "machine");
      tile.type = "button";
      tile.setAttribute("aria-label", machine.id + " " + types[machine.type]);
      const canvas = element("canvas");
      canvas.width = 280;
      canvas.height = 146;
      canvas.setAttribute("aria-hidden", "true");
      drawMachine(canvas, machine.type);
      const details = element("span", "", "tile-details");
      const state = element("span", "", "tile-state");
      const signal = element("span", "", "tile-signal");
      const reading = element("span", "", "tile-reading");
      reading.append(state, signal);
      details.append(element("strong", machine.id), element("span", types[machine.type], "machine-type"));
      tile.append(canvas, details, reading);
      tile.addEventListener("click", () => {
        selected = machine.id;
        renderPark();
        renderEditor(true);
        if (window.matchMedia("(max-width: 730px)").matches) byId("editor-title").focus();
      });
      machineViews.set(machine.id, { tile, state, signal });
      rack.append(tile);
    }
    row.append(heading, rack);
    view.append(row);
  }
  byId("zones").replaceChildren(view);
  byId("machine-count").textContent = machines.length + " machines";
}

function renderPark() {
  if (!machineViews.size) createPark(snapshot.machines);
  snapshot.machines.forEach((machine) => {
    const { tile, state, signal } = machineViews.get(machine.id);
    tile.setAttribute("aria-pressed", String(machine.id === selected));
    tile.dataset.state = machine.reading?.state ?? "WAITING";
    state.textContent = machine.reading ? states[machine.reading.state] : "Prête";
    signal.textContent = machine.reading ? number.format(machine.reading.temperature) + " °C" : "";
  });
}

function initializeForm() {
  const controls = byId("sensor-inputs");
  for (const [key, label, unit, min, max] of fields) {
    const wrapper = element("label", label + " (" + unit + ")");
    const input = element("input");
    Object.assign(input, { name: key, type: "number", step: "0.01", min, max, placeholder: "Auto" });
    wrapper.append(input);
    controls.append(wrapper);
  }
}

function renderEditor(updateForm) {
  const machine = snapshot.machines.find(({ id }) => id === selected);
  if (!machine) return;
  const dashboard = byId("dashboard");
  dashboard.hidden = !snapshot.dashboard_url;
  if (snapshot.dashboard_url) {
    const url = new URL(snapshot.dashboard_url);
    url.hash = "";
    url.searchParams.set("machine", machine.id);
    dashboard.href = url;
    dashboard.textContent = "Voir " + machine.id + " dans le dashboard";
  }
  byId("editor-title").textContent = machine.id + " · " + types[machine.type];
  byId("editor-subtitle").textContent = "Zone " + machine.zone + " · Fog " + machine.zone;
  form.hidden = false;
  if (updateForm || !drafts.has(machine.id)) {
    const values = drafts.get(machine.id) ?? machine.controls;
    for (const control of form.querySelectorAll("input, select")) {
      control.value = values[control.name] ?? "";
    }
    byId("load-value").value = form.elements.load.value + " %";
  }
  const reading = machine.reading;
  const values = byId("reading-values");
  byId("last-reading").hidden = false;
  byId("reading-time").textContent = reading
    ? time.format(new Date(reading.timestamp)) + " · " + states[reading.state]
    : "Cette machine attend sa première publication.";
  values.replaceChildren();
  for (const [key, label, unit] of fields) {
    if (reading?.[key] == null) continue;
    const metric = element("div");
    metric.append(element("dt", label), element("dd", number.format(reading[key]) + " " + unit));
    values.append(metric);
  }
}

async function refresh() {
  if (refreshing || mutating) return;
  refreshing = true;
  const requestRevision = revision;
  try {
    const data = await api();
    if (requestRevision !== revision) return;
    snapshot = data;
    selected ??= snapshot.machines.find(({ id }) => id === requestedMachine)?.id
      ?? snapshot.machines[0]?.id;
    renderPark();
    renderEditor(false);
  } catch {
    if (requestRevision !== revision) return;
    if (snapshot) {
      snapshot.broker_connected = false;
    } else {
      byId("zones").textContent = "Impossible de charger le parc. Nouvelle tentative en cours…";
    }
  } finally {
    refreshing = false;
    renderConnection();
  }
}

async function mutate(action) {
  if (mutating) return;
  mutating = true;
  revision += 1;
  byId("fields").disabled = true;
  renderConnection();
  try {
    await action();
  } catch (error) {
    notice(error.message, true);
  } finally {
    mutating = false;
    byId("fields").disabled = false;
    renderConnection();
    refresh();
  }
}

initializeForm();
form.addEventListener("input", () => {
  drafts.set(selected, Object.fromEntries(new FormData(form)));
  byId("load-value").value = form.elements.load.value + " %";
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  const target = selected;
  const controls = Object.fromEntries(new FormData(form));
  Object.keys(controls).forEach((key) => {
    if (key !== "state") controls[key] = controls[key] === "" ? null : Number(controls[key]);
  });
  mutate(async () => {
    const result = await api("/machines/" + target, controls);
    snapshot.machines = snapshot.machines.map((machine) => machine.id === result.id ? result : machine);
    drafts.delete(target);
    renderPark();
    renderEditor(true);
    notice("Mesure " + target + " confirmée par le broker MQTT.");
  });
});
byId("stream").addEventListener("click", () => {
  mutate(async () => {
    const result = await api("/stream", { enabled: !snapshot.streaming });
    snapshot.streaming = result.streaming;
    notice(result.streaming ? "Flux des 12 machines démarré." : "Flux arrêté. Vous pouvez publier une mesure à la fois.");
  });
});
refresh();
window.setInterval(refresh, 1200);
