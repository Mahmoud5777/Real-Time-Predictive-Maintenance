
import { useEffect, useState } from "react";

function Header({ activePage, connectionError, lastUpdated }) {
  const [currentDate, setCurrentDate] = useState(() => new Date());

  useEffect(() => {
    const timer = window.setInterval(() => {
      setCurrentDate(new Date());
    }, 15_000);

    return () => window.clearInterval(timer);
  }, []);

  const pageTitles = {
    overview: {
      title: "Vue d'ensemble",
      description: "Surveillez vos machines et anticipez les pannes.",
    },
    machines: {
      title: "Machines industrielles",
      description: "Consultez l'état et les mesures de vos équipements.",
    },
    predictions: {
      title: "Maintenance prédictive",
      description: "Détectez les anomalies et anticipez les défaillances.",
    },
    alerts: {
      title: "Centre des alertes",
      description: "Consultez les incidents et suivez leur résolution.",
    },
    fog: {
      title: "Surveillance Fog",
      description: "Suivez les ressources et les tâches des nœuds Fog.",
    },
    simulation: {
      title: "Simulation de routage",
      description: "Suivez les machines de l’Atelier et testez le routage avec des scénarios Fog.",
    },
    "fog-simulation": {
      title: "Simulation Fog",
      description: "Testez la charge des machines et le routage collaboratif entre nœuds Fog.",
    },
    events: {
      title: "Événements et migrations",
      description: "Consultez les traitements, migrations et événements Fog.",
    },
  };

  const currentPage = pageTitles[activePage] || pageTitles.overview;

  return (
    <header className="dashboard-header">
      <div>
        <h1>{currentPage.title}</h1>
        <p>{currentPage.description}</p>
      </div>

      {activePage === "simulation" ? (
        <div className="system-status simulation">Scénario local</div>
      ) : (
        <div className="header-right">
          <div className={`system-status${connectionError ? " offline" : ""}`}>
            <span className={`status-dot${connectionError ? " offline" : ""}`}></span>
            {connectionError ? "API indisponible" : "Données synchronisées"}
          </div>

          <div className="header-date">
            {currentDate.toLocaleDateString("fr-FR", {
              day: "2-digit",
              month: "short",
              year: "numeric",
            })}
            {lastUpdated && (
              <small>
                Actualisé à{" "}
                {lastUpdated.toLocaleTimeString("fr-FR", {
                  hour: "2-digit",
                  minute: "2-digit",
                  second: "2-digit",
                })}
                {" · "}
                Actualisation toutes les 15 s
              </small>
            )}
          </div>
        </div>
      )}
    </header>
  );
}

export default Header;
