const STORAGE_PREFIX = "fogmonitor.simulated-migration.v1.";

export function makeSimulatedMigration(machineId, sourceNode, destinationNode) {
  const id = crypto.randomUUID?.() ?? Array.from(
    crypto.getRandomValues(new Uint8Array(16)),
    (byte) => byte.toString(16).padStart(2, "0"),
  ).join("");
  return {
    event_id: id,
    timestamp: new Date().toISOString(),
    machine_id: machineId,
    source_node: sourceNode,
    destination_node: destinationNode,
  };
}

function parseMigration(value) {
  try {
    const event = JSON.parse(value);
    const fields = ["event_id", "timestamp", "machine_id", "source_node", "destination_node"];
    if (!fields.every((field) => typeof event?.[field] === "string" && event[field].length > 0) ||
      event.source_node === event.destination_node || !Number.isFinite(Date.parse(event.timestamp))) {
      return null;
    }
    return event;
  } catch {
    return null;
  }
}

export function mergeSimulatedMigrations(current, added) {
  const events = new Map([...current, ...added].map((event) => [event.event_id, event]));
  return [...events.values()].sort((a, b) =>
    b.timestamp.localeCompare(a.timestamp) || b.event_id.localeCompare(a.event_id));
}

export function readSimulatedMigrations() {
  try {
    const storage = window.localStorage;
    const events = Object.keys(storage)
      .filter((key) => key.startsWith(STORAGE_PREFIX))
      .map((key) => parseMigration(storage.getItem(key)))
      .filter(Boolean);
    return mergeSimulatedMigrations([], events);
  } catch {
    return [];
  }
}

export function saveSimulatedMigration(event) {
  try {
    window.localStorage.setItem(STORAGE_PREFIX + event.event_id, JSON.stringify(event));
    return true;
  } catch {
    return false;
  }
}

export function subscribeToSimulatedMigrations(onMigration) {
  function onStorage(event) {
    if (!event.key?.startsWith(STORAGE_PREFIX)) return;
    const migration = parseMigration(event.newValue);
    if (migration) onMigration(migration);
  }
  window.addEventListener("storage", onStorage);
  return () => window.removeEventListener("storage", onStorage);
}
