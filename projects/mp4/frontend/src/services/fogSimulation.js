export const SIMULATION_ZONES = [
  {
    zone: "A",
    fogId: "fog-a",
    label: "Fog A",
    threshold: 80,
    defaultMachines: [
      { machineId: "M01", load: 25 },
      { machineId: "M02", load: 20 },
      { machineId: "M03", load: 15 },
      { machineId: "M04", load: 10 },
    ],
  },
  {
    zone: "B",
    fogId: "fog-b",
    label: "Fog B",
    threshold: 75,
    defaultMachines: [
      { machineId: "M05", load: 18 },
      { machineId: "M06", load: 14 },
      { machineId: "M07", load: 12 },
      { machineId: "M08", load: 8 },
    ],
  },
  {
    zone: "C",
    fogId: "fog-c",
    label: "Fog C",
    threshold: 85,
    defaultMachines: [
      { machineId: "M09", load: 16 },
      { machineId: "M10", load: 12 },
      { machineId: "M11", load: 10 },
      { machineId: "M12", load: 8 },
    ],
  },
];

export const DEFAULT_MACHINE_LOADS = Object.fromEntries(
  SIMULATION_ZONES.flatMap((zone) =>
    zone.defaultMachines.map((machine) => [machine.machineId, machine.load])
  )
);

export const DEFAULT_FOG_CAPACITIES = Object.fromEntries(
  SIMULATION_ZONES.map((zone) => [zone.fogId, 100])
);

export function getZoneForMachine(machineId) {
  return (
    SIMULATION_ZONES.find((zone) =>
      zone.defaultMachines.some((machine) => machine.machineId === machineId)
    ) ?? SIMULATION_ZONES[0]
  );
}

/**
 * Compute simulated CPU, RAM, queue length, availability status, and MP2 load score
 * for each Fog node based on its zone's machine loads and configured capacity.
 */
export function computeFogStates(machineLoads, fogCapacities) {
  return SIMULATION_ZONES.map((zoneConfig) => {
    const totalLoad = zoneConfig.defaultMachines.reduce(
      (sum, machine) => sum + Number(machineLoads[machine.machineId] ?? machine.load),
      0
    );
    const capacity = Number(fogCapacities[zoneConfig.fogId] ?? 100);

    if (capacity <= 0) {
      return {
        ...zoneConfig,
        totalLoad,
        capacity: 0,
        cpu: 0,
        ram: 0,
        queuedTasks: 0,
        status: "offline",
        statusLabel: "Hors ligne",
        score: Number.POSITIVE_INFINITY,
      };
    }

    const scale = 100 / capacity;
    const cpu = Math.min(100, Math.max(0, Math.round((10.5 + totalLoad * 0.58) * scale)));
    const ram = Math.min(100, Math.max(0, Math.round((21.7 + totalLoad * 0.333) * scale)));
    const queuedTasks = cpu >= 50 ? Math.max(1, Math.floor((cpu - 44) / 6)) : 0;
    const isOverloaded = cpu >= zoneConfig.threshold || ram >= zoneConfig.threshold;
    const score = cpu * 0.4 + ram * 0.4 + Math.min(queuedTasks * 5, 100) * 0.2;

    return {
      ...zoneConfig,
      totalLoad,
      capacity,
      cpu,
      ram,
      queuedTasks,
      status: isOverloaded ? "overloaded" : "available",
      statusLabel: isOverloaded ? "Surchargé" : "Disponible",
      score,
    };
  });
}

/**
 * Mirrors MP2 scheduler/scheduling_policy.py (select_destination & select_recovery_destination):
 * - If source Fog is available (online & under threshold), execute locally.
 * - If source Fog is overloaded or offline, migrate/recover to the available candidate Fog
 *   with the lowest load score (cpu*0.4 + ram*0.4 + min(queue*5, 100)*0.2).
 */
export function computeRoutingDecision(machineId, fogStates) {
  const sourceZone = getZoneForMachine(machineId);
  const sourceFog =
    fogStates.find((fog) => fog.fogId === sourceZone.fogId) ?? fogStates[0];

  if (sourceFog.status === "available") {
    return {
      machineId,
      sourceFog,
      destinationFog: sourceFog,
      mode: "local",
      badge: "Exécution locale",
      reason: `${sourceFog.label} est sous son seuil et conserve la tâche.`,
    };
  }

  const candidates = fogStates
    .filter((fog) => fog.fogId !== sourceFog.fogId && fog.status === "available")
    .sort((a, b) => a.score - b.score);

  const bestCandidate = candidates[0] ?? null;

  if (sourceFog.status === "offline") {
    if (bestCandidate) {
      return {
        machineId,
        sourceFog,
        destinationFog: bestCandidate,
        mode: "recovery",
        badge: "Récupération",
        reason: `${sourceFog.label} est hors ligne ; la tâche est reprise par ${bestCandidate.label} (score ${bestCandidate.score.toFixed(1)}).`,
      };
    }

    return {
      machineId,
      sourceFog,
      destinationFog: null,
      mode: "unavailable",
      badge: "Indisponible",
      reason: `${sourceFog.label} est hors ligne et aucun autre nœud Fog n'est disponible.`,
    };
  }

  if (bestCandidate) {
    return {
      machineId,
      sourceFog,
      destinationFog: bestCandidate,
      mode: "migrated",
      badge: "Migration",
      reason: `${sourceFog.label} dépasse son seuil (${sourceFog.threshold} %) ; la tâche est migrée vers ${bestCandidate.label} (score ${bestCandidate.score.toFixed(1)}).`,
    };
  }

  return {
    machineId,
    sourceFog,
    destinationFog: sourceFog,
    mode: "congested",
    badge: "Surcharge locale",
    reason: `${sourceFog.label} dépasse son seuil (${sourceFog.threshold} %), mais aucun autre nœud Fog n'est disponible.`,
  };
}

export function buildOverloadLoads(currentLoads, fogId) {
  const zone = SIMULATION_ZONES.find((item) => item.fogId === fogId);
  if (!zone) return currentLoads;

  const overloadProfile = [45, 35, 30, 25];
  const nextLoads = { ...currentLoads };
  zone.defaultMachines.forEach((machine, index) => {
    nextLoads[machine.machineId] = overloadProfile[index] ?? 35;
  });
  return nextLoads;
}
