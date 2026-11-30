const FOG_ZONES = [
  { id: "FOG_A", zone: "A", label: "Fog A", threshold: 80 },
  { id: "FOG_B", zone: "B", label: "Fog B", threshold: 75 },
  { id: "FOG_C", zone: "C", label: "Fog C", threshold: 85 },
];

export const workshopUrl = import.meta.env.VITE_WORKSHOP_URL || "http://127.0.0.1:8090/";

export async function getWorkshopSnapshot(signal) {
  const response = await fetch("/api/atelier", { cache: "no-store", signal });
  if (!response.ok) throw new Error("Atelier indisponible");
  const snapshot = await response.json();
  if (!Array.isArray(snapshot?.machines)) throw new Error("Réponse de l’Atelier invalide");
  return snapshot;
}

export function simulationMachines(liveMachines, workshopMachines) {
  const dashboardById = new Map(liveMachines.map((machine) => [machine.machine_id, machine]));
  const workshopById = new Map(workshopMachines.map((machine) => [machine.id, machine]));
  const ids = [...new Set([...workshopById.keys(), ...dashboardById.keys()])].sort();
  return ids.map((id) => {
    const live = dashboardById.get(id);
    const workshop = workshopById.get(id);
    return {
      id,
      name: live?.name ?? id,
      zone: workshop?.zone ?? live?.zone,
      controls: workshop?.controls,
      reading: workshop?.reading ?? live?.latestMeasurement,
      health: live?.status,
    };
  });
}

export function simulateNodes(liveNodes, overrides) {
  const liveById = new Map(liveNodes.map((node) => [node.node_id, node]));
  return FOG_ZONES.map((fog) => {
    const live = liveById.get(fog.id);
    const override = overrides[fog.id] ?? {};
    const liveOffline = live?.status === "offline" || live?.heartbeat_stale
      || live?.effective_supervision_status === "UNREACHABLE";
    const liveDegraded = ["warning", "degraded"].includes(live?.status);
    const offline = override.availability === "offline"
      || (override.availability !== "online" && liveOffline);
    const cpu = override.cpu ?? live?.cpu_usage;
    const ram = override.ram ?? live?.ram_usage;
    const queued = override.queued ?? live?.queue_length;
    const degraded = cpu >= fog.threshold || ram >= fog.threshold
      || (override.cpu == null && override.ram == null && liveDegraded);
    let status = "unknown";
    if (offline) status = "offline";
    else if (degraded) status = "degraded";
    else if (cpu != null && ram != null && (live || override.availability === "online")) status = "online";

    return { ...fog, cpu, ram, queued, status, live, override };
  });
}

// Keep the same candidate filter and load score as MP2's scheduling policy.
export function simulateDispatch(source, nodes) {
  if (!source || source.status === "unknown") return { source, kind: "unknown" };
  if (source.status === "offline") return { source, kind: "offline" };
  if (source.status === "online") return { source, destination: source, kind: "local" };

  const candidates = nodes
    .filter((node) => node.id !== source.id && node.status === "online")
    .map((node) => ({
      node,
      score: node.cpu * 0.4 + node.ram * 0.4 + Math.min((node.queued ?? 0) * 5, 100) * 0.2,
    }))
    .sort((left, right) => left.score - right.score);

  if (candidates.length) return { source, destination: candidates[0].node, kind: "migration" };
  if (nodes.some((node) => node.id !== source.id && node.status === "unknown")) {
    return { source, kind: "unknown" };
  }
  return { source, destination: source, kind: "no-destination" };
}
