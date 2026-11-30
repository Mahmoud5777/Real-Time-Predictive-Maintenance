import { useEffect, useState } from "react";
import { getWorkshopSnapshot, simulateDispatch, simulateNodes, simulationMachines, workshopUrl } from "../services/schedulingSimulation";
import "./SchedulingSimulator.css";

const OVERLOAD_SECONDS = 30;
const readingFormat = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
const timeFormat = new Intl.DateTimeFormat("fr-FR", { timeStyle: "medium" });
const percent = (value) => value == null ? "N/D" : readingFormat.format(value) + " %";
const stateLabels = {
  RUNNING: "En marche", IDLE: "Au repos", STOPPED: "À l’arrêt", FAULT: "En défaut",
  operational: "En marche", idle: "Au repos", offline: "À l’arrêt", critical: "En défaut",
};
const healthLabels = {
  operational: "Normal", warning: "Warning", critical: "Critical", idle: "Au repos", offline: "À l’arrêt",
};
const fogLabels = {
  online: "Disponible", degraded: "Surchargé", offline: "Hors ligne", unknown: "Inconnu",
};
const decisionLabels = {
  local: "Exécution locale",
  migration: "Transfert simulé",
  "no-destination": "Maintien local",
  offline: "Routage indisponible",
  unknown: "En attente des données Fog",
};

function temporaryOverload(threshold) {
  return {
    cpu: Math.min(100, threshold + 10),
    availability: "online",
    expiresAt: Date.now() + OVERLOAD_SECONDS * 1_000,
  };
}

function SensorReading({ machine, workshopHref, onOpenMachine }) {
  const reading = machine?.reading;
  const metrics = [
    ["Température", reading?.temperature, "°C"],
    ["Vibrations", reading?.vibration, "mm/s"],
    ["Vitesse", reading?.speed, "tr/min"],
    ["Courant", reading?.current, "A"],
    ["Pression", reading?.pressure, "bar"],
    ["Puissance", reading?.power, "kW"],
    ["Fréquence", reading?.frequency, "Hz"],
  ].filter(([, value]) => value != null);
  const date = new Date(reading?.timestamp);

  return (
    <section className="scheduling-readings" aria-labelledby="scheduling-readings">
      <h2 id="scheduling-readings">{machine ? `Mesures de ${machine.id}` : "Mesures des machines"}</h2>
      {reading ? (
        <>
          <dl>
            {metrics.map(([label, value, unit]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{readingFormat.format(value)} {unit}</dd>
              </div>
            ))}
          </dl>
          {Number.isFinite(date.getTime()) && (
            <time dateTime={date.toISOString()}>Dernière mesure à {timeFormat.format(date)}</time>
          )}
        </>
      ) : <p>Aucune mesure reçue pour cette sélection.</p>}
      <div className="scheduling-links">
        <a href={workshopHref} target="_blank" rel="noreferrer">Ouvrir {machine?.id ?? "les machines"} dans l’Atelier</a>
        {machine?.health && <button type="button" onClick={onOpenMachine}>Voir dans Machines</button>}
      </div>
    </section>
  );
}

function ResourceControl({ node, field, label, max, threshold, onChange }) {
  const value = node[field];
  const displayValue = field === "queued" ? value ?? "N/D" : percent(value);
  return (
    <label className="scheduling-resource">
      <span>{label}</span>
      <input type="range" min="0" max={Math.max(value ?? 0, max)} step={field === "queued" ? 1 : 0.1} value={value ?? 0}
        aria-label={`${label} ${node.label}`} aria-valuetext={String(displayValue)}
        onChange={(event) => onChange(node.id, { [field]: event.target.valueAsNumber })} />
      <output data-over={threshold != null && value >= threshold}>{displayValue}</output>
    </label>
  );
}

function FogScenario({ node, route, onChange, onReset }) {
  const { live, override } = node;
  return (
    <section className="scheduling-fog" aria-label={`Scénario ${node.label}`}>
      <div className="scheduling-fog-heading">
        <h3>{node.label}</h3>
        <span className="scheduling-status" data-state={node.status}>{fogLabels[node.status]}</span>
      </div>
      <p className="scheduling-live-fog">
        {live ? `Relevé MP3 · CPU ${percent(live.cpu_usage)} · RAM ${percent(live.ram_usage)} · File ${live.queue_length ?? "N/D"}`
          : "Télémétrie MP3 indisponible"}
      </p>
      <div className="scheduling-fog-inputs">
        <ResourceControl node={node} field="cpu" label="CPU" max={100} threshold={node.threshold} onChange={onChange} />
        <ResourceControl node={node} field="ram" label="RAM" max={100} threshold={node.threshold} onChange={onChange} />
        <ResourceControl node={node} field="queued" label="File" max={30} onChange={onChange} />
        <label className="scheduling-availability">
          <span>Disponibilité</span>
          <select value={override.availability ?? "live"} aria-label={`Disponibilité ${node.label}`}
            onChange={(event) => onChange(node.id, { availability: event.target.value })}>
            <option value="live">Selon MP3</option>
            <option value="online">Forcer en ligne</option>
            <option value="offline">Forcer hors ligne</option>
          </select>
        </label>
      </div>
      <p className="scheduling-queue">Seuil CPU ou RAM à {percent(node.threshold)}</p>
      {node.status === "degraded" && (
        <p className="scheduling-zone-route">
          {route.kind === "migration" ? `Transfert simulé vers ${route.destination.label}`
            : route.kind === "unknown" ? "En attente des données des autres Fogs"
            : "Aucun Fog disponible · Maintien local"}
        </p>
      )}
      {Object.keys(override).length > 0 && (
        <div className="scheduling-fog-recovery">
          {override.expiresAt && <small>Retour automatique à {timeFormat.format(override.expiresAt)}</small>}
          <button type="button" onClick={() => onReset(node.id)} aria-label={`Rétablir ${node.label}`}>Retour aux valeurs MP3</button>
        </div>
      )}
    </section>
  );
}

export default function SchedulingSimulator({
  active, liveMachines, liveNodes, dashboardError, machineId, onSelectMachine, onOpenMachine, onNavigate,
  onSimulatedMigration,
}) {
  const [workshop, setWorkshop] = useState(null);
  const [workshopError, setWorkshopError] = useState(false);
  const [overrides, setOverrides] = useState({});
  const [attempts, setAttempts] = useState([]);

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let timer;

    async function refreshWorkshop() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5_000)]);
        const snapshot = await getWorkshopSnapshot(signal);
        if (controller.signal.aborted) return;
        setWorkshop(snapshot);
        setWorkshopError(false);
      } catch {
        if (!controller.signal.aborted) setWorkshopError(true);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refreshWorkshop, 1_500);
      }
    }

    refreshWorkshop();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [active]);

  useEffect(() => {
    const deadlines = Object.values(overrides).map(({ expiresAt }) => expiresAt).filter(Boolean);
    if (!deadlines.length) return;
    const timer = window.setTimeout(() => {
      const now = Date.now();
      setOverrides((current) => Object.fromEntries(
        Object.entries(current).filter(([, override]) => !override.expiresAt || override.expiresAt > now)
      ));
    }, Math.max(0, Math.min(...deadlines) - Date.now()));
    return () => window.clearTimeout(timer);
  }, [overrides]);

  const machines = simulationMachines(liveMachines, workshop?.machines ?? []);
  const selected = machines.find((machine) => machine.id === machineId) ?? machines[0];
  const nodes = simulateNodes(liveNodes, overrides);
  const route = simulateDispatch(nodes.find((node) => node.zone === selected?.zone), nodes);
  const workshopHref = new URL(workshopUrl);
  if (selected) workshopHref.searchParams.set("machine", selected.id);

  const explanation = {
    local: "Le Fog d’origine dispose des ressources nécessaires.",
    migration: "Le Fog d’origine dépasse son seuil. Le scheduler choisit le Fog disponible le moins chargé.",
    "no-destination": "Aucun autre Fog disponible sous son seuil. Le scheduler garde la tâche sur le Fog d’origine.",
    offline: "Le Fog d’origine est hors ligne. Le scheduler refuse le routage de cette nouvelle tâche.",
    unknown: "La simulation attend les relevés Fog nécessaires pour choisir une destination.",
  }[route.kind];

  function changeFog(id, values) {
    setOverrides((current) => ({ ...current, [id]: { ...current[id], expiresAt: undefined, ...values } }));
  }

  function recordAttempt(machine, decision) {
    if (!machine || decision.kind === "unknown") return;
    if (decision.kind === "migration") {
      onSimulatedMigration(machine.id, decision.source.id, decision.destination.id);
    }
    setAttempts((current) => [
      { ...decision, machineId: machine.id, number: (current[0]?.number ?? 0) + 1 },
      ...current.slice(0, 5),
    ]);
  }

  function overloadFog(node) {
    const setup = temporaryOverload(node.threshold);
    const nextNodes = simulateNodes(liveNodes, { ...overrides, [node.id]: setup });
    const source = nextNodes.find(({ id }) => id === node.id);
    const machine = selected?.zone === node.zone ? selected : machines.find(({ zone }) => zone === node.zone);
    setOverrides((current) => ({ ...current, [node.id]: setup }));
    if (machine) {
      onSelectMachine(machine.id);
      recordAttempt(machine, simulateDispatch(source, nextNodes));
    }
  }

  function resetFog(id) {
    setOverrides((current) => Object.fromEntries(Object.entries(current).filter(([nodeId]) => nodeId !== id)));
  }

  return (
    <div className="dashboard-content scheduling-simulator">
      <section className="scheduling-route" aria-labelledby="scheduling-route-title">
        <div className="scheduling-route-content">
          <h2 id="scheduling-route-title">{selected ? `Routage de ${selected.id}` : "Routage d’une machine"}</h2>
          <div className="scheduling-route-path" data-migrated={route.kind === "migration"} aria-live="polite">
            {route.source && <strong>{route.source.label}</strong>}
            {route.kind === "migration" && <><span aria-hidden="true">→</span><strong>{route.destination.label}</strong></>}
            <span className="scheduling-decision">{decisionLabels[route.kind]}</span>
          </div>
          <p>{explanation}</p>
        </div>
        <div className="scheduling-test-controls">
          <label>
            <span>Machine à tester</span>
            <select value={selected?.id ?? ""} disabled={!machines.length}
              onChange={(event) => onSelectMachine(event.target.value)}>
              {!machines.length && <option value="">Aucune machine</option>}
              {machines.map((machine) => (
                <option key={machine.id} value={machine.id}>
                  {machine.id}{machine.zone && ` · Fog ${machine.zone}`}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="scheduling-primary" onClick={() => recordAttempt(selected, route)}
            disabled={!selected || route.kind === "unknown"}>
            {selected ? `Tester ${selected.id}` : "Tester le routage"}
          </button>
        </div>
      </section>

      <div className="scheduling-controls">
        <div>
          <h2>Machines de l’Atelier et scénarios Fog</h2>
          <p>La charge et les capteurs des machines se règlent dans l’Atelier.</p>
          <p className="scheduling-source" data-warning={workshopError || !workshop?.broker_connected}>
            {workshopError ? "Atelier indisponible · Dernières données disponibles"
              : !workshop ? "Connexion à l’Atelier…"
              : !workshop.broker_connected ? "Atelier connecté · MQTT indisponible"
              : workshop.streaming ? "Atelier connecté · Flux actif" : "Atelier connecté · Flux arrêté"}
          </p>
        </div>
        <div className="scheduling-actions">
          {nodes.map((node) => (
            <button key={node.id} type="button"
              disabled={!machines.some((machine) => machine.zone === node.zone) || nodes.every((fog) => fog.status === "unknown")}
              onClick={() => overloadFog(node)}>
              Surcharger {node.label}
            </button>
          ))}
          <button type="button" disabled={!Object.keys(overrides).length} onClick={() => setOverrides({})}>
            Réinitialiser les Fogs
          </button>
        </div>
      </div>
      <p className="scheduling-note">La surcharge rapide lance un essai de {OVERLOAD_SECONDS} secondes. Les réglages manuels restent actifs jusqu’au retour aux valeurs MP3.</p>

      {dashboardError && <p className="scheduling-source" data-warning="true">Actualisation MP3 indisponible · Dernière télémétrie reçue</p>}
      <div className="scheduling-zones">
        {nodes.map((node) => (
          <section className="scheduling-zone" key={node.id} aria-label={`Zone ${node.zone}`}>
            <h3 className="scheduling-zone-title">Zone {node.zone}</h3>
            <div className="scheduling-machines">
              {machines.filter((machine) => machine.zone === node.zone).map((machine) => {
                const state = machine.controls?.state ?? machine.reading?.state;
                const health = healthLabels[machine.health];
                return (
                  <div className="scheduling-machine" key={machine.id} data-selected={machine.id === selected?.id}>
                    <button type="button" title={machine.name} aria-pressed={machine.id === selected?.id}
                      onClick={() => onSelectMachine(machine.id)}>{machine.id}</button>
                    <span className="scheduling-machine-state">
                      <span>{stateLabels[state] ?? "État inconnu"}</span>
                      {health && <small data-health={machine.health}>{health}</small>}
                    </span>
                    <span className="scheduling-machine-load" title="Charge réglée dans l’Atelier">
                      {percent(machine.controls?.load)}
                    </span>
                  </div>
                );
              })}
              {!machines.some((machine) => machine.zone === node.zone) && <p>Aucune machine disponible.</p>}
            </div>
            <FogScenario node={node} route={simulateDispatch(node, nodes)} onChange={changeFog} onReset={resetFog} />
          </section>
        ))}
      </div>

      <div className="scheduling-details">
        <SensorReading machine={selected} workshopHref={workshopHref.href}
          onOpenMachine={onOpenMachine} />
        <section className="scheduling-history" aria-labelledby="scheduling-history">
          <h2 id="scheduling-history">Essais de routage</h2>
          <div role="status">
            {attempts[0] && <p className="scheduling-sr-only">
              Essai {attempts[0].number} pour {attempts[0].machineId}. {decisionLabels[attempts[0].kind]}.
            </p>}
          </div>
          {attempts.length === 0 ? <p>Lancez un test pour enregistrer une décision.</p> : (
            <ul>
              {attempts.map((attempt) => (
                <li key={attempt.number}>
                  <strong>{attempt.machineId}</strong>
                  <span>{attempt.source.label}{attempt.kind === "migration" && ` → ${attempt.destination.label}`}</span>
                  <span>{decisionLabels[attempt.kind]}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="scheduling-links">
            <button type="button" onClick={() => onNavigate("fog")}>Surveillance Fog</button>
            <button type="button" onClick={() => onNavigate("events", "simulated")}>Voir les migrations simulées</button>
            <button type="button" onClick={() => onNavigate("events", "migrations")}>Voir les migrations réelles</button>
          </div>
        </section>
      </div>
    </div>
  );
}
