# Lot 4 — Collaborative Fog Computing

Guide d’installation, de simulation et de déploiement LAN du lot « intégration, supervision et validation ». Les commandes ci-dessous partent de la racine du dépôt et utilisent PowerShell 5.1 ou 7 avec Docker Desktop et Compose v2.

## Architecture

Le PC central héberge le scheduler MP2 et le broker MQTT. Il envoie les tâches vers Fog A, Fog B et Fog C via leurs API HTTP; les événements et échanges de coordination passent par MQTT. En simulation, les quatre rôles tournent sur le même PC avec un broker dédié `lot4-sim-mosquitto` et le réseau Docker isolé `lot4-sim-network`. Le broker MP2 existant reste séparé.

Prometheus collecte les métriques HTTP des services et Blackbox Exporter sonde `/health` et le port TCP MQTT. Grafana présente le dashboard existant UID `lot4-overview`. Les ports Grafana, Prometheus et Blackbox sont liés à `127.0.0.1` en configuration locale.

| Service | Port hôte (valeurs par défaut) | Usage |
|---|---:|---|
| Scheduler MP2 LAN | 8100 | API et métriques du scheduler central |
| Fog A/B/C LAN | 8101 / 8102 / 8103 | API HTTP des nÅ“uds distants |
| Scheduler Lot 4 simulation | 8110 | Scheduler de simulation locale |
| Fog A/B/C simulation | 8201 / 8202 / 8203 | API des nœuds simulés |
| MQTT MP2 | 1884 local, 1883 LAN central | Broker MP2 |
| MQTT simulation | 1885 local | Broker indépendant de simulation |
| Prometheus / Blackbox (défaut) | 9090 / 9115 | Supervision, interfaces locales |
| Grafana (défaut) | 3002 | Dashboard, interface locale |

## Prérequis et configuration

- Windows 10/11, PowerShell 5.1 ou 7, Docker Desktop démarré et Compose v2.
- Pour le LAN physique: quatre PC sur un réseau privé routable, IPv4 fixes ou réservées, accès TCP selon le tableau ci-dessus.
- Les scripts ne configurent pas le pare-feu implicitement. Les `.env` locaux ne sont jamais remplacés silencieusement; les fichiers générés restent dans `automation/config/generated/`.

Préparer Grafana avant de démarrer la supervision:

```powershell
if (-not (Test-Path .\deployment\lot4\core\monitoring\.env)) { Copy-Item .\deployment\lot4\core\monitoring\.env.example .\deployment\lot4\core\monitoring\.env }
notepad .\deployment\lot4\core\monitoring\.env
```

Remplacer `GRAFANA_ADMIN_PASSWORD` par un secret aléatoire unique. Ce fichier est ignoré par Git. Le compose local n’expose Grafana que sur la boucle locale. Pour changer plus tard le mot de passe d’une base Grafana déjà initialisée, utiliser l’interface Grafana ou `grafana-cli admin reset-admin-password` dans le conteneur; modifier l’environnement seul ne change pas un compte existant.

## Simulation locale

Vérifier/Créer le réseau dédié sans toucher aux autres réseaux:

```powershell
docker network inspect lot4-sim-network *> $null
if ($LASTEXITCODE -ne 0) { docker network create lot4-sim-network }
```

Démarrer les trois Fog simulés (ce compose démarre également le broker MQTT isolé), puis le scheduler et le monitoring:

```powershell
docker compose -f .\deployment\lot4\core\fog-node\docker-compose.fog-local-sim.yml up -d --build
docker compose -f .\deployment\lot4\core\central\docker-compose.scheduler-lan-sim.yml up -d
& .\deployment\lot4\core\scripts\Manage-Lot4-Monitoring.ps1 -Action Start -Mode Local
```

Contrôler l’état et les endpoints sans lancer de scénario de tâches MP2:

```powershell
docker ps --filter name=lot4 --filter name=mp2-scheduler-lan-sim
Invoke-RestMethod http://localhost:8110/health
Invoke-RestMethod http://localhost:8201/health
Invoke-RestMethod http://localhost:8202/health
Invoke-RestMethod http://localhost:8203/health
& .\deployment\lot4\core\scripts\Test-Lot4.ps1
```

Interfaces: Prometheus `http://localhost:9090`, Grafana `http://localhost:3002`, Blackbox `http://localhost:9115`. Arrêt ciblé sans supprimer de données:

```powershell
docker compose -f .\deployment\lot4\core\central\docker-compose.scheduler-lan-sim.yml stop
docker compose -f .\deployment\lot4\core\fog-node\docker-compose.fog-local-sim.yml stop
& .\deployment\lot4\core\scripts\Manage-Lot4-Monitoring.ps1 -Action Stop -Mode Local
```

## Déploiement sur quatre PC

Les fichiers Compose opérationnels restent dans `core/` : le Compose Central orchestre MP2 et Mosquitto; `fog-node/docker-compose.fog-remote.yml` expose les profils indépendants `fog-a`, `fog-b` et `fog-c`. Ne lancer qu’un rôle Fog sur son PC dédié.

Le workflow physique officiel — JSON, préparation protégée des configurations, installation, pare-feu, déploiement de chaque rôle et arrêt — est documenté dans le [runbook Automation](../automation/README_DEPLOYMENT.md). Utiliser ce runbook plutôt que de combiner des commandes Compose manuelles avec les configurations générées par JSON.

### Supervision LAN

Depuis Central, le déploiement démarre le monitoring après le Scheduler et Mosquitto. Pour un démarrage ou un redémarrage séparé, générer la configuration depuis le JSON confirmé puis utiliser le gestionnaire Core:

```powershell
& .\deployment\lot4\automation\Set-Lot4ConfigFromJson.ps1 -Role central
& .\deployment\lot4\core\scripts\Manage-Lot4-Monitoring.ps1 -Action Start -Mode LAN
```

Le fichier LAN opérationnel est généré depuis le template Core vers `automation/config/generated/prometheus-lan.yml`, un chemin ignoré par Git. Le gestionnaire exige le secret Grafana local, conserve le projet Compose `lot4-physical-central`, vérifie les ports avant le démarrage et refuse un port occupé sans arrêter un autre projet. Les trois interfaces restent liées à `127.0.0.1`.

Le template LAN collecte `/metrics` sur les quatre services HTTP et utilise Blackbox pour les health checks et MQTT. Consulter l'état et les targets via les API locales du monitoring, sans solliciter directement les Fog:

```powershell
& .\deployment\lot4\core\scripts\Manage-Lot4-Monitoring.ps1 -Action Status
& .\deployment\lot4\core\scripts\Test-Lot4.ps1 -Mode LAN
```

Pour effectuer plus tard un vrai test de connectivité depuis PC 1, utiliser le script LAN séparé:

```powershell
& .\deployment\lot4\core\scripts\Test-Lot4-LAN.ps1 `
  -ConfigPath .\deployment\lot4\automation\config\deployment.json
```

Ce test utilise les adresses et ports du JSON et contacte réellement les endpoints `/health`; ne l'exécuter qu'une fois le LAN et les adresses confirmés.

## Pare-feu

Le script pare-feu unique est appelé depuis Automation. Mettre à jour `automation/config/deployment.json` sur chaque PC et confirmer les adresses (`addressesConfirmed: true`) avant l’application. Sans `-Apply`, la commande affiche le plan sans modifier Windows Firewall; `-WhatIf` reste disponible avec `-Apply`.

```powershell
& .\deployment\lot4\automation\Configure-Firewall.ps1 -Role central
& .\deployment\lot4\automation\Configure-Firewall.ps1 -Role central -Apply
& .\deployment\lot4\automation\Configure-Firewall.ps1 -Role fog-a
& .\deployment\lot4\automation\Configure-Firewall.ps1 -Role fog-a -Apply
```

Central autorise MQTT/TCP depuis les trois Fog et le Scheduler/TCP depuis le sous-réseau configuré. Chaque Fog autorise son API/TCP depuis Central uniquement. Les ports MQTT, Scheduler et Fog suivent les valeurs du JSON. Prometheus, Grafana et Blackbox restent liés à `127.0.0.1` et ne sont pas ouverts au LAN. Aucun port UDP n’est ajouté. Les anciennes règles reconnues bloquent l’application avec leurs noms affichés; elles ne sont jamais supprimées automatiquement.

## Métriques et dashboard

Prometheus scrape les métriques exportées par les endpoints `/metrics` MP2 et Lot 4. Blackbox utilise `probe_success` pour HTTP et TCP. Les compteurs de tâches terminées et migrations peuvent n’avoir aucune série avant le premier événement; les histogrammes de dispatch/RTO/traitement ne donnent une moyenne que s’il existe des observations. Le panneau file d’attente affiche un zéro réel quand le service rapporte une file vide; « aucune donnée » indique l’absence de snapshot.

Les métriques de tâches échouées et migrations sont définies dans le collecteur MP2; elles ne sont pas supposées présentes tant qu’aucun événement à labels n’a été enregistré. Aucune métrique de débit de migrations distincte n’est inventée. Les alertes sont dans `monitoring/alert_rules.yml`.

Le dashboard n’a qu’une source JSON (`monitoring/grafana/dashboards/lot4-overview.json`); le script `Update-Lot4-Dashboard.ps1` synchronise la copie de provisioning. La datasource a l’UID stable `prometheus`, cible `lot4-prometheus:9090` et son provisioning est monté dans Grafana. En simulation locale, Grafana rejoint le réseau isolé partagé avec Prometheus. Après changement des fichiers Compose/provisioning, relancer `Manage-Lot4-Monitoring.ps1 -Action Start` avec le mode approprié; le gestionnaire garde le projet `lot4-physical-central` et les volumes nommés existants.

## Validation

```powershell
& .\deployment\lot4\core\scripts\Validate-Lot4-Config.ps1
& .\deployment\lot4\core\scripts\Test-Lot4.ps1
```

`Validate-Lot4-Config.ps1` vérifie les fichiers Core, scripts PowerShell, dashboards et Compose; il utilise `promtool` s'il est installé, sans dépendre d'un conteneur Prometheus en cours d'exécution. `Test-Lot4.ps1` vérifie l'état des services, les endpoints et les targets de la simulation locale (`-Mode Local`) ou du monitoring LAN (`-Mode LAN`). Le mode LAN lit les targets de Prometheus localement; il ne lance pas de requêtes directes vers les Fog. Le test réseau réel s'exécute avec `automation\Test-Lot4.ps1` depuis Central et reste à réaliser sur les quatre machines.

## Démonstration universitaire reproductible

1. Démarrer la simulation locale et la supervision selon les étapes ci-dessus.
2. Contrôler les services et Fog connus du scheduler:

   ```powershell
   Invoke-RestMethod http://localhost:8110/health
   Invoke-RestMethod http://localhost:8110/nodes
   Invoke-RestMethod http://localhost:8201/health
   Invoke-RestMethod http://localhost:8202/health
   Invoke-RestMethod http://localhost:8203/health
   & .\deployment\lot4\core\scripts\Test-Lot4.ps1
   ```

3. Ouvrir `http://localhost:3002`, s’authentifier avec le compte et le secret de `monitoring/.env`, puis afficher le dashboard `Lot4 - Collaborative Fog Computing`. Présenter la disponibilité, les checks HTTP, MQTT et les jauges des trois Fog nodes. Dans Prometheus (`http://localhost:9090/targets`), montrer les 19 targets locales et MP2 en état `UP`.
4. Les panneaux de tâches, dispatch, RTO et migrations restent vides tant qu’aucun événement correspondant n’a été produit. Si la démonstration doit inclure une tâche, soumettre explicitement une requête au scheduler puis suivre son ID; cette action métier est distincte de la validation automatique:

   ```powershell
   $taskId = [guid]::NewGuid().ToString()
   $request = @{
     source_fog_id = 'fog-a'
     task = @{
       task_id = $taskId
       task_type = 'demonstration'
       priority = 'LOW'
       payload = @{}
     }
   } | ConvertTo-Json -Depth 5
   Invoke-RestMethod -Method Post -Uri http://localhost:8110/dispatch `
     -ContentType 'application/json' -Body $request
   Start-Sleep -Seconds 3
   Invoke-RestMethod -Uri "http://localhost:8110/tasks/$taskId"
   ```

   Les requêtes complétées font apparaître le débit de tâches; aucune migration/RTO n’est garantie par cette tâche unique. Pour le LAN, répéter la démonstration depuis PC 1 après les vérifications d’adresses et de pare-feu. Ce test physique n’a pas encore été exécuté.

## Dépannage

- **Target Prometheus `down`:** vérifier `/metrics`, IP/port, routage et pare-feu; `/health` et `/metrics` sont des chemins distincts.
- **Health `probe_success=0`:** ouvrir `http://IP:PORT/health` depuis PC 1 et vérifier que la réponse HTTP est 200.
- **MQTT inaccessible:** confirmer l’écoute centrale sur 1883 et la résolution d’adresse; la sonde TCP ne valide pas l’authentification MQTT.
- **Dashboard/datasource absents:** vérifier les deux mounts de provisioning, l’UID `prometheus`, les logs `docker logs lot4-grafana` et le chemin monté `/var/lib/grafana/dashboards`.
- **Métriques sans données:** distinguer une série inexistante faute d’événement d’une target indisponible (`up=0`). Ne pas transformer une absence d’événement en zéro ou en moyenne nulle.
- **Réseau local absent:** créer uniquement `lot4-sim-network`; ne pas supprimer les réseaux MP2/MP3/MP4.

## Limites

Le déploiement physique sur quatre PC, le routage réel, le pare-feu du laboratoire et les sondes entre machines ne peuvent pas être certifiés sur le PC actuel. Le broker MP2 LAN est configuré en accès anonyme par la configuration Mosquitto existante; le garder sur réseau de confiance, limiter le pare-feu et ne jamais faire de redirection publique. La configuration Grafana est fournie avec secrets externes et écoute localement par défaut.
