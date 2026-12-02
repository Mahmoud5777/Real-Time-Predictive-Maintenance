# Lot 4 — Déploiement distribué

Lot 4 déploie MP2 sur quatre PC reliés par LAN/VPN :

- **Central** : Scheduler MP2, Mosquitto et monitoring (Prometheus, Grafana, Blackbox Exporter).
- **Fog A, Fog B et Fog C** : un service Fog indépendant sur chaque PC.

## Structure de référence

- [`core/`](core/) contient les fichiers Compose opérationnels, les configurations de monitoring et les scripts Core.
- [`automation/`](automation/) contient la préparation JSON, la configuration protégée et l’orchestration PowerShell.

## Workflow officiel

Le runbook [`automation/README_DEPLOYMENT.md`](automation/README_DEPLOYMENT.md) est la procédure unique pour :

1. confirmer les adresses et ports dans `automation/config/deployment.json`;
2. préparer séparément Central et chaque rôle Fog;
3. examiner puis, si nécessaire, appliquer les règles de pare-feu;
4. déployer Central et chaque Fog indépendamment;
5. démarrer, contrôler et arrêter le monitoring et les services.

Les services de monitoring restent liés à `127.0.0.1`. Le gestionnaire refuse un port déjà occupé sans arrêter un autre projet; les ports Prometheus/Grafana peuvent notamment entrer en conflit avec MP4 sur le même PC.