import { useEffect, useState } from "react";
import { apiRequest } from "../services/api";

const MAX_TRUSTED_LATENCY_SECONDS = 86400;
const HOUR_MS = 60 * 60 * 1000;
const REFRESH_MS = 15_000;

function toDateTimeLocal(value) {
  const pad = (number) => String(number).padStart(2, "0");
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}T${pad(value.getHours())}:${pad(value.getMinutes())}`;
}

function getLatestCompletedUtcHourRange(now = new Date()) {
  const endUtc = new Date(now);
  endUtc.setUTCMinutes(0, 0, 0);

  const startUtc = new Date(endUtc.getTime() - HOUR_MS);

  return {
    from: startUtc.toISOString(),
    to: endUtc.toISOString(),
  };
}

const METRIC_LABELS = {
  measurement_count: "Mesures enregistrées",
  prediction_count: "Prédictions générées",
  mean_temperature: "Température moyenne",
  mean_vibration: "Vibration moyenne",
  mean_current: "Courant moyen",
  mean_power: "Puissance moyenne",
  mean_speed: "Vitesse moyenne",
  mean_frequency: "Fréquence moyenne",
  mean_risk_score: "Risque moyen",
  anomaly_count: "Anomalies détectées",
  anomaly_ratio: "Taux d'anomalies",
  critical_prediction_count: "Prédictions critiques",
  mean_ingest_latency_s: "Latence moyenne d'ingestion",
  clock_skew_count: "Décalages d'horloge",
};

const DISPLAY_ORDER = [
  "measurement_count", "prediction_count", "mean_temperature",
  "mean_vibration", "mean_current", "mean_power", "mean_speed",
  "mean_frequency", "mean_risk_score", "anomaly_count", "anomaly_ratio",
  "critical_prediction_count", "mean_ingest_latency_s", "clock_skew_count",
];

function formatValue(value, unit) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  const number = Number(value);
  if (["observations", "predictions", "alerts"].includes(unit)) {
    return new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 }).format(number);
  }
  if (unit === "ratio") return `${(number * 100).toFixed(2)} %`;
  const suffix = {
    degC: " °C", "mm/s": " mm/s", A: " A", kW: " kW",
    rpm: " rpm", Hz: " Hz", s: " s", bar: " bar",
  }[unit] ?? (unit ? ` ${unit}` : "");
  return `${new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 }).format(number)}${suffix}`;
}

function MetricCard({ item }) {
  return (
    <article className="analytics-metric-card">
      <span className="analytics-metric-label">{METRIC_LABELS[item.metric] ?? item.metric.replaceAll("_", " ")}</span>
      <strong>{formatValue(item.value, item.unit)}</strong>
      <small>
        {Number(item.sample_size ?? 0).toLocaleString("fr-FR")} échantillons
        {item.quality === "LOW_SAMPLE" ? " · échantillon faible" : ""}
        {item.stale ? " · données anciennes" : ""}
      </small>
    </article>
  );
}

function DataState({ children, type = "info" }) {
  return <div className={`analytics-state ${type}`} role="status">{children}</div>;
}

async function readReport(period, followLatest, signal) {
  function read(path, range, limit, filters = {}) {
    const params = new URLSearchParams({ ...range, limit, ...filters });
    return apiRequest(`/api/v1/${path}?${params}`, { signal });
  }

  const [kpis, ranking, models] = await Promise.allSettled([
    read("analytics/kpis", period, 100, { scope: "plant" }),
    read("analytics/risk-ranking", period, 100),
    read("analytics/model-comparison", period, 100),
  ]);
  const data = Array.isArray(kpis.value?.items) ? kpis.value : null;
  const report = {
    period,
    data,
    risk: Array.isArray(ranking.value?.items) ? ranking.value : { error: true },
    comparison: Array.isArray(models.value?.items) ? models.value : { error: true },
  };

  if (!data || data.items.length || signal.aborted) return report;

  const openHour = {
    from: period.to,
    to: new Date(new Date(period.to).getTime() + HOUR_MS).toISOString(),
  };
  const [measurements, predictions, current] = await Promise.allSettled([
    read("measurements", period, 1),
    read("predictions", period, 1),
    followLatest ? read("measurements", openHour, 1) : null,
  ]);
  const counts = [measurements.value?.meta?.total, predictions.value?.meta?.total];
  report.empty = counts.some((count) => count > 0) ? "pending"
    : counts.every((count) => count === 0) ? "no-data" : "unknown";
  report.currentMeasurements = current.value?.meta?.total;
  return report;
}

function AnalyticsPanel() {
  const [manualPeriod, setManualPeriod] = useState(null);
  const [draft, setDraft] = useState(null);
  const [report, setReport] = useState(null);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    let timer;

    async function refresh() {
      const period = manualPeriod ?? getLatestCompletedUtcHourRange();
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]);
      const result = await readReport(period, !manualPeriod, signal);
      if (controller.signal.aborted) return;
      setReport(result);
      timer = window.setTimeout(refresh, REFRESH_MS);
    }

    refresh();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [manualPeriod, revision]);

  const period = manualPeriod ?? report?.period ?? getLatestCompletedUtcHourRange();
  const { from, to } = draft ?? {
    from: toDateTimeLocal(new Date(period.from)),
    to: toDateTimeLocal(new Date(period.to)),
  };
  const visibleReport = report?.period.from === period.from ? report : null;
  const loading = !visibleReport;
  const { data, risk, comparison } = visibleReport ?? {};

  function applyPeriod(event) {
    event.preventDefault();
    setError("");

    if (!draft) {
      setRevision((current) => current + 1);
      return;
    }

    if (!from || !to) {
      setError("Veuillez renseigner les deux dates.");
      return;
    }

    const start = new Date(from);
    const end = new Date(to);
    if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime()) || start >= end) {
      setError("La date de début doit précéder la date de fin.");
      return;
    }

    if (end.getTime() - start.getTime() !== HOUR_MS) {
      setError("Choisissez une période d’une heure.");
      return;
    }

    if (start.getTime() % HOUR_MS !== 0) {
      setError("Les dates doivent être alignées sur des heures UTC entières.");
      return;
    }

    if (end > new Date(getLatestCompletedUtcHourRange().to)) {
      setError("Choisissez une heure déjà terminée.");
      return;
    }

    setManualPeriod({ from: start.toISOString(), to: end.toISOString() });
    setDraft(null);
  }

  function followLatest() {
    setError("");
    setDraft(null);
    setManualPeriod(null);
    setRevision((current) => current + 1);
  }

  const metrics = data?.items ?? [];
  const metricByName = new Map(metrics.map((item) => [item.metric, item]));
  const latencyMetric = metricByName.get("mean_ingest_latency_s");
  const latencyInvalid = latencyMetric && (
    !Number.isFinite(Number(latencyMetric.value)) ||
    Number(latencyMetric.value) < 0 ||
    Number(latencyMetric.value) > MAX_TRUSTED_LATENCY_SECONDS
  );
  const orderedMetrics = DISPLAY_ORDER
    .map((name) => metricByName.get(name))
    .filter((item) => item && !(item.metric === "mean_ingest_latency_s" && latencyInvalid));
  const unavailable = Object.entries(data?.unavailable_metrics ?? {});
  const riskItems = risk?.items ?? [];
  const modelItems = comparison?.items ?? [];
  const periodLabel = data?.from_ && data?.to
    ? `${new Date(data.from_).toLocaleString("fr-FR")} – ${new Date(data.to).toLocaleString("fr-FR")}`
    : "Période sélectionnée";

  return (
    <section className="overview-section analytics-section">
      <div className="overview-section-heading analytics-heading">
        <div>
          <h2>Analytics Cloud — MP3</h2>
          <p className="analytics-period">{periodLabel}</p>
        </div>
        <span>{data?.meta?.total ?? 0} indicateurs</span>
      </div>
      <form className="analytics-period-form" onSubmit={applyPeriod}>
        <label>Début<input type="datetime-local" value={from} onChange={(event) => setDraft({ from: event.target.value, to })} /></label>
        <label>Fin<input type="datetime-local" value={to} onChange={(event) => setDraft({ from, to: event.target.value })} /></label>
        <button type="submit" disabled={loading}>{loading ? "Chargement…" : "Actualiser les Analytics"}</button>
        {(manualPeriod || draft) && <button type="button" onClick={followLatest}>Suivre la dernière heure</button>}
      </form>
      <p className="analytics-footnote">{manualPeriod
        ? "Période historique sélectionnée."
        : "La page suit automatiquement la dernière heure terminée. Modifiez les dates pour consulter l’historique."}</p>
      {error && <DataState type="error">{error}</DataState>}
      {loading && <DataState>Chargement des indicateurs Cloud…</DataState>}
      {!loading && orderedMetrics.length > 0 && (
        <div className="analytics-metrics-grid">
          {orderedMetrics.map((item) => <MetricCard key={`${item.metric}-${item.scope_value}-${item.bucket_start}`} item={item} />)}
        </div>
      )}
      {!loading && orderedMetrics.length === 0 && (
        <DataState type={data ? "info" : "error"}>
          {({
            "no-data": "Aucune mesure ni prédiction reçue pendant cette heure.",
            pending: "Des données sont disponibles pour cette heure. MP3 prépare les indicateurs.",
            unknown: "Aucun indicateur disponible pour cette heure.",
          })[visibleReport.empty] ?? (data ? "Aucun indicateur disponible pour cette heure." : "Impossible de lire les indicateurs MP3. Nouvel essai automatique.")}
          {visibleReport.currentMeasurements > 0 && (
            <> L’heure en cours contient déjà {visibleReport.currentMeasurements.toLocaleString("fr-FR")} mesures. Ses indicateurs seront affichés après la fin de l’heure.</>
          )}
        </DataState>
      )}
      {latencyInvalid && (
        <DataState type="warning">
          Latence d'ingestion non affichée : la valeur historique dépasse 24 h et ne représente pas une mesure fiable
          du délai réel de traitement. Les timestamps simulés et la date d'ingestion doivent être distingués.
        </DataState>
      )}
      <div className="analytics-two-columns">
        <div className="analytics-subpanel">
          <div className="analytics-subheading"><h3>Machines — classement du risque</h3><span>{risk?.meta?.total ?? 0} machines</span></div>
          {risk?.error ? <DataState type="warning">Classement temporairement indisponible.</DataState> :
            riskItems.length ? (
              <ol className="analytics-risk-list">
                {riskItems.slice(0, 8).map((item, index) => (
                  <li key={`${item.scope_value}-${item.bucket_start}`}>
                    <span className="analytics-rank">{index + 1}</span>
                    <span className="analytics-risk-machine">{item.scope_value}</span>
                    <strong>{formatValue(item.value, item.unit)}</strong>
                    <small>{item.sample_size} prédictions</small>
                  </li>
                ))}
              </ol>
            ) : <DataState>Aucun classement de risque pour cette heure.</DataState>}
        </div>
        <div className="analytics-subpanel">
          <div className="analytics-subheading"><h3>Distribution par version du modèle</h3><span>{comparison?.meta?.total ?? 0} indicateurs</span></div>
          <p className="analytics-disclaimer">Ces données décrivent les distributions des prédictions ; elles ne mesurent pas la précision du modèle.</p>
          {comparison?.error ? <DataState type="warning">Distribution temporairement indisponible.</DataState> :
            modelItems.length ? (
              <div className="analytics-model-list">
                {modelItems.map((item) => (
                  <div key={`${item.scope_value}-${item.metric}-${item.bucket_start}`}>
                    <span>{item.scope_value}</span>
                    <strong>{METRIC_LABELS[item.metric] ?? item.metric}</strong>
                    <small>{formatValue(item.value, item.unit)} · {item.sample_size} échantillons</small>
                  </div>
                ))}
              </div>
            ) : <DataState>Aucune donnée de comparaison de modèle pour cette heure.</DataState>}
        </div>
      </div>
      {orderedMetrics.length > 0 && unavailable.length > 0 && (
        <details className="analytics-unavailable">
          <summary>{unavailable.length} métriques non calculables avec les données actuelles</summary>
          <ul>{unavailable.map(([name, reason]) => <li key={name}><strong>{name.replaceAll("_", " ")}</strong> : {reason}</li>)}</ul>
        </details>
      )}
      <p className="analytics-footnote">Les volumes affichés couvrent uniquement la fenêtre horaire sélectionnée ; ils ne représentent pas le total de l’historique conservé.</p>
      <p className="analytics-footnote">Source : API Analytics MP3 / cache horaire PostgreSQL. Les valeurs absentes ne sont pas remplacées par zéro.</p>
    </section>
  );
}

export default AnalyticsPanel;
