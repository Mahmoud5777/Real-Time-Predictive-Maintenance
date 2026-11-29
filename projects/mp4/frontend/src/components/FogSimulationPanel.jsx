import { useMemo, useState } from "react";
import {
  DEFAULT_FOG_CAPACITIES,
  DEFAULT_MACHINE_LOADS,
  buildOverloadLoads,
  computeFogStates,
  computeRoutingDecision,
} from "../services/fogSimulation";

const MP1_SENSORS = [
  { key: "temperature", label: "Température", unit: " °C" },
  { key: "vibration", label: "Vibrations", unit: " mm/s" },
  { key: "speed", label: "Vitesse", unit: " tr/min" },
  { key: "current", label: "Courant", unit: " A" },
  { key: "pressure", label: "Pression", unit: " bar" },
  { key: "power", label: "Puissance", unit: " kW" },
];

const HEALTH_LABELS = {
  operational: "Normal",
  normal: "Normal",
  warning: "Warning",
  critical: "Critical",
  idle: "Au repos",
  offline: "Hors service",
  unknown: "Inconnu",
};

function formatSensorValue(value, unit = "") {
  if (value == null || value === "") return "N/D";
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return `${value}${unit}`;
  const formatted = Number.isInteger(numeric) ? numeric : numeric.toFixed(1);
  return `${formatted}${unit}`;
}

function formatTime(date) {
  return date.toLocaleTimeString("fr-FR", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatTimestamp(value) {
  if (!value) return "Non disponible";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Non disponible";
  return parsed.toLocaleString("fr-FR");
}

function FogSimulationPanel({
  machines = [],
  latestMeasurements = {},
  latestPredictions = {},
}) {
  const [selectedMachineId, setSelectedMachineId] = useState("M01");
  const [machineLoads, setMachineLoads] = useState(DEFAULT_MACHINE_LOADS);
  const [fogCapacities, setFogCapacities] = useState(DEFAULT_FOG_CAPACITIES);
  const [routingTrials, setRoutingTrials] = useState([]);

  const machineMap = useMemo(
    () => new Map(machines.map((machine) => [machine.machine_id, machine])),
    [machines]
  );

  const fogStates = useMemo(
    () => computeFogStates(machineLoads, fogCapacities),
    [machineLoads, fogCapacities]
  );

  const routing = useMemo(
    () => computeRoutingDecision(selectedMachineId, fogStates),
    [selectedMachineId, fogStates]
  );

  const selectedMachine = machineMap.get(selectedMachineId) ?? null;
  const selectedMeasurement = latestMeasurements[selectedMachineId] ?? null;
  const selectedPrediction = latestPredictions[selectedMachineId] ?? null;

  const handleMachineLoadChange = (machineId, value) => {
    setSelectedMachineId(machineId);
    setMachineLoads((current) => ({
      ...current,
      [machineId]: Number(value),
    }));
  };

  const handleCapacityChange = (fogId, value) => {
    setFogCapacities((current) => ({
      ...current,
      [fogId]: Number(value),
    }));
  };

  const handleOverloadSelectedFog = () => {
    const targetFogId = routing.sourceFog.fogId;
    setMachineLoads((current) => buildOverloadLoads(current, targetFogId));
  };

  const handleReset = () => {
    setMachineLoads(DEFAULT_MACHINE_LOADS);
    setFogCapacities(DEFAULT_FOG_CAPACITIES);
  };

  const handleTestMachine = () => {
    const trial = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      timestamp: formatTime(new Date()),
      machineId: selectedMachineId,
      machineLoad: machineLoads[selectedMachineId] ?? 0,
      sourceLabel: routing.sourceFog.label,
      destinationLabel: routing.destinationFog?.label ?? "Aucun nœud",
      mode: routing.mode,
      badge: routing.badge,
      reason: routing.reason,
      sourceCpu: routing.sourceFog.cpu,
      destinationCpu: routing.destinationFog?.cpu ?? null,
    };

    setRoutingTrials((current) => [trial, ...current].slice(0, 20));
  };

  return (
    <div className="fog-simulation-page">
      {/* 1. Bandeau de routage de la machine sélectionnée */}
      <section className={`sim-routing-card mode-${routing.mode}`}>
        <div className="sim-routing-info">
          <span className="sim-routing-eyebrow">
            Routage de {selectedMachineId}
          </span>

          <div className="sim-routing-headline">
            <h2 className="sim-routing-path">
              {routing.sourceFog.label} &rarr;{" "}
              {routing.destinationFog ? routing.destinationFog.label : "Aucun nœud"}
            </h2>
            <span className={`sim-routing-badge mode-${routing.mode}`}>
              {routing.badge}
            </span>
          </div>

          <p className="sim-routing-reason">{routing.reason}</p>
        </div>

        <div className="sim-routing-actions">
          <button
            type="button"
            className="sim-primary-btn"
            onClick={handleTestMachine}
          >
            Tester {selectedMachineId}
          </button>
        </div>
      </section>

      {/* 2. Machines et nœuds Fog par zone */}
      <section className="sim-zones-section">
        <div className="sim-section-header">
          <div>
            <h2>Machines et nœuds Fog</h2>
            <p>Réglez la charge de chaque machine et la capacité de son Fog.</p>
          </div>

          <div className="sim-section-actions">
            <button
              type="button"
              className="sim-secondary-btn"
              onClick={handleOverloadSelectedFog}
            >
              Surcharger {routing.sourceFog.label}
            </button>
            <button
              type="button"
              className="sim-secondary-btn"
              onClick={handleReset}
            >
              Réinitialiser
            </button>
          </div>
        </div>

        <div className="sim-zones-grid">
          {fogStates.map((fog) => {
            const isSource = routing.sourceFog.fogId === fog.fogId;
            const isDestination =
              routing.destinationFog?.fogId === fog.fogId &&
              routing.destinationFog.fogId !== routing.sourceFog.fogId;

            return (
              <div
                key={fog.fogId}
                className={`sim-zone-card${isSource ? " is-source" : ""}${
                  isDestination ? " is-destination" : ""
                }`}
              >
                <div className="sim-zone-header">
                  <h3>Zone {fog.zone}</h3>
                  {isDestination && (
                    <span className="sim-zone-target-tag">Cible</span>
                  )}
                </div>

                <div className="sim-machines-list">
                  {fog.defaultMachines.map((machine) => {
                    const isSelected = selectedMachineId === machine.machineId;
                    const load = machineLoads[machine.machineId] ?? machine.load;

                    return (
                      <div
                        key={machine.machineId}
                        className={`sim-machine-row${isSelected ? " selected" : ""}`}
                        onClick={() => setSelectedMachineId(machine.machineId)}
                      >
                        <button
                          type="button"
                          className="sim-machine-id-btn"
                          onClick={(event) => {
                            event.stopPropagation();
                            setSelectedMachineId(machine.machineId);
                          }}
                        >
                          {machine.machineId}
                        </button>

                        <input
                          type="range"
                          min="0"
                          max="100"
                          step="1"
                          value={load}
                          aria-label={`Charge de ${machine.machineId}`}
                          className="sim-slider"
                          onChange={(event) =>
                            handleMachineLoadChange(
                              machine.machineId,
                              event.target.value
                            )
                          }
                        />

                        <span className="sim-percent-value">{load} %</span>
                      </div>
                    );
                  })}
                </div>

                <div className="sim-zone-divider" />

                <div className="sim-fog-status-block">
                  <div className="sim-fog-header">
                    <h4>{fog.label}</h4>
                    <span className={`sim-fog-badge status-${fog.status}`}>
                      {fog.statusLabel}
                    </span>
                  </div>

                  <div className="sim-metric-row">
                    <span className="sim-metric-label">CPU</span>
                    <div className="sim-progress-track">
                      <div
                        className={`sim-progress-fill${
                          fog.cpu >= fog.threshold ? " overloaded" : ""
                        }`}
                        style={{ width: `${fog.cpu}%` }}
                      />
                      <span
                        className="sim-threshold-marker"
                        style={{ left: `${fog.threshold}%` }}
                        title={`Seuil ${fog.threshold} %`}
                      />
                    </div>
                    <span className="sim-metric-value">{fog.cpu} %</span>
                  </div>

                  <div className="sim-metric-row">
                    <span className="sim-metric-label">RAM</span>
                    <div className="sim-progress-track">
                      <div
                        className={`sim-progress-fill${
                          fog.ram >= fog.threshold ? " overloaded" : ""
                        }`}
                        style={{ width: `${fog.ram}%` }}
                      />
                      <span
                        className="sim-threshold-marker"
                        style={{ left: `${fog.threshold}%` }}
                        title={`Seuil ${fog.threshold} %`}
                      />
                    </div>
                    <span className="sim-metric-value">{fog.ram} %</span>
                  </div>

                  <div className="sim-fog-meta">
                    <span>
                      Seuil {fog.threshold} % &middot; {fog.queuedTasks} en file
                    </span>
                    {Number.isFinite(fog.score) && (
                      <span className="sim-fog-score">
                        Score {fog.score.toFixed(1)}
                      </span>
                    )}
                  </div>

                  <div className="sim-capacity-row">
                    <span className="sim-capacity-label">Capacité</span>
                    <input
                      type="range"
                      min="0"
                      max="100"
                      step="5"
                      value={fog.capacity}
                      aria-label={`Capacité de ${fog.label}`}
                      className="sim-slider"
                      onChange={(event) =>
                        handleCapacityChange(fog.fogId, event.target.value)
                      }
                    />
                    <span className="sim-percent-value">{fog.capacity} %</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* 3. Mesures MP1 et Essais de routage */}
      <section className="sim-bottom-grid">
        <div className="sim-card">
          <div className="sim-card-header">
            <div>
              <h3>Mesures MP1 de {selectedMachineId}</h3>
              <p>
                {selectedMachine?.name
                  ? `${selectedMachine.name} · Zone ${selectedMachine.zone ?? routing.sourceFog.zone}`
                  : `Dernières mesures capteurs · Zone ${routing.sourceFog.zone}`}
              </p>
            </div>
            {selectedMachine?.status && (
              <span
                className={`sim-health-pill status-${selectedMachine.status.toLowerCase()}`}
              >
                {HEALTH_LABELS[selectedMachine.status.toLowerCase()] ??
                  selectedMachine.status}
              </span>
            )}
          </div>

          {selectedMeasurement ? (
            <>
              <div className="sim-sensors-grid">
                {MP1_SENSORS.map((sensor) => (
                  <div key={sensor.key} className="sim-sensor-item">
                    <span>{sensor.label}</span>
                    <strong>
                      {formatSensorValue(
                        selectedMeasurement[sensor.key],
                        sensor.unit
                      )}
                    </strong>
                  </div>
                ))}
              </div>

              <div className="sim-mp1-footer">
                <span>
                  Dernière mesure : {formatTimestamp(selectedMeasurement.timestamp)}
                </span>
                {selectedPrediction && (
                  <span>
                    Risque IA :{" "}
                    <strong>
                      {selectedPrediction.risk_score != null
                        ? `${Math.round(selectedPrediction.risk_score)} %`
                        : "N/D"}
                    </strong>
                    {selectedPrediction.predicted_fault
                      ? ` (${selectedPrediction.predicted_fault})`
                      : ""}
                  </span>
                )}
              </div>
            </>
          ) : (
            <div className="sim-empty-state">
              Aucune mesure MP1 récente reçue pour {selectedMachineId}. La
              simulation de routage reste active avec la charge configurée (
              {machineLoads[selectedMachineId] ?? 0} %).
            </div>
          )}
        </div>

        <div className="sim-card">
          <div className="sim-card-header">
            <div>
              <h3>Essais de routage</h3>
              <p>
                Historique des tests déclenchés ({routingTrials.length}{" "}
                {routingTrials.length > 1 ? "essais" : "essai"})
              </p>
            </div>
            {routingTrials.length > 0 && (
              <button
                type="button"
                className="sim-ghost-btn"
                onClick={() => setRoutingTrials([])}
              >
                Effacer
              </button>
            )}
          </div>

          {routingTrials.length === 0 ? (
            <div className="sim-empty-state">
              Cliquez sur « Tester {selectedMachineId} » pour enregistrer un
              essai de routage dans le journal.
            </div>
          ) : (
            <div className="sim-trials-list">
              {routingTrials.map((trial) => (
                <div key={trial.id} className="sim-trial-item">
                  <div className="sim-trial-top">
                    <div className="sim-trial-route">
                      <span className="sim-trial-machine">
                        {trial.machineId}
                      </span>
                      <strong>
                        {trial.sourceLabel} &rarr; {trial.destinationLabel}
                      </strong>
                      <span className={`sim-routing-badge mode-${trial.mode}`}>
                        {trial.badge}
                      </span>
                    </div>
                    <span className="sim-trial-time">{trial.timestamp}</span>
                  </div>
                  <p className="sim-trial-reason">{trial.reason}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

export default FogSimulationPanel;
