# Runbook — déploiement distribué Lot 4

Cette procédure est le workflow opérationnel de référence. Elle utilise les Compose de [`../core/`](../core/) via les scripts PowerShell d’Automation. Exécuter les commandes depuis la racine du dépôt, sur la machine indiquée.

## Architecture et prérequis

| Machine | Rôle Lot 4 |
|---|---|
| Central | Scheduler MP2, Mosquitto, Prometheus, Grafana, Blackbox Exporter |
| Fog A | Service Fog A indépendant |
| Fog B | Service Fog B indépendant |
| Fog C | Service Fog C indépendant |

Chaque PC doit disposer de Windows PowerShell 5.1 ou PowerShell 7, du dépôt complet à la même structure de chemins, de Docker Desktop/Compose v2 et d’un accès au même LAN/VPN privé. Les étapes de déploiement exigent un accès au moteur Docker. L’application du pare-feu exige une console élevée.

## 1. Confirmer le JSON

Sur une machine de préparation, vérifier les adresses et ports dans [`config/deployment.json`](config/deployment.json). Garder `addressesConfirmed` à `false` jusqu’à ce que Central et les trois Fog aient été confirmés; ne jamais y enregistrer de secret.

```powershell
.\deployment\lot4\automation\Validate-DeploymentJson.ps1
```

Cette validation est statique : elle ne démarre aucun service et ne contacte pas les autres PC; aucune élévation n’est requise. Copier le JSON validé vers chaque clone avant d’y préparer son rôle.

## 2. Préparer les configurations locales

Sur chaque PC, exécuter une fois la commande correspondant à son rôle. Ces commandes produisent les fichiers ignorés dans `automation\config\generated\`; le déploiement les régénère également à partir du JSON.

```powershell
.\deployment\lot4\automation\Set-Lot4ConfigFromJson.ps1 -Role central
.\deployment\lot4\automation\Set-Lot4ConfigFromJson.ps1 -Role fog-a
.\deployment\lot4\automation\Set-Lot4ConfigFromJson.ps1 -Role fog-b
.\deployment\lot4\automation\Set-Lot4ConfigFromJson.ps1 -Role fog-c
```

Cette génération locale ne requiert pas l’élévation; elle écrit les fichiers ignorés dans `automation\config\generated\` et crée une sauvegarde horodatée si un fichier généré existant doit changer.

`Install-Lot4.ps1 -Role <central|fog-a|fog-b|fog-c>` vérifie Docker et prépare les fichiers d’exemple Core manquants; Docker doit être disponible. Il ne démarre pas de conteneur et ne remplace pas un `.env` déjà présent.

`Write-Lot4EnvFile.ps1` est le helper utilisé par le générateur; son interface est `-Path <fichier> -ManagedValues <dictionnaire> [-UpdateExisting]`. Sans `-UpdateExisting`, il refuse de remplacer un fichier existant qui diffère. Avec cette option, il crée une sauvegarde horodatée, met à jour uniquement les clés gérées et conserve les autres lignes. Le générateur ne lui passe que des paramètres non secrets et écrit dans `config\generated\`. Les `.env` locaux, dont celui de monitoring, ne doivent pas être copiés dans `deployment.json` ni affichés dans les journaux.

Le `.env` local `core\monitoring\.env` doit contenir `GRAFANA_ADMIN_PASSWORD` avant le démarrage du monitoring. S’il manque, le gestionnaire s’arrête en nommant le fichier et la variable, sans afficher de valeur.

Pour (re)générer la configuration LAN Central sans démarrer de conteneur, appeler directement `.\deployment\lot4\automation\Set-Lot4ConfigFromJson.ps1 -Role central`. Le démarrage du monitoring reste une action distincte, gérée par `Manage-Lot4-Monitoring.ps1`.

## 3. Préparer chaque machine

Sur Central, puis séparément sur chacun des Fog, préparer le rôle avec Docker disponible :

```powershell
.\deployment\lot4\automation\Install-Lot4.ps1 -Role central
```

Remplacer `central` par `fog-a`, `fog-b` ou `fog-c` sur les PC correspondants. Cette étape ne déploie rien; elle ne nécessite pas de privilèges administrateur Windows, mais Docker Engine doit être accessible.

## 4. Examiner et appliquer le pare-feu

Sur chaque PC, l’aperçu est sans effet réel et ne requiert pas l’élévation administrateur :

```powershell
.\deployment\lot4\automation\Configure-Firewall.ps1 -Role central
```

Remplacer le rôle selon la machine. Après examen du plan et confirmation du JSON, l’application réelle nécessite une console administrateur :

```powershell
.\deployment\lot4\automation\Configure-Firewall.ps1 -Role central -Apply
```

`-WhatIf` permet de prévisualiser une invocation avec `-Apply`; sans `-Apply`, Windows Firewall n’est pas modifié. Les règles suivent les ports et sources du JSON, et ne suppriment pas silencieusement les règles existantes.

## 5. Déployer Central et les Fog

Ces commandes effectuent un déploiement Docker réel. Exécuter Central sur le PC Central, puis une commande indépendante sur chaque PC Fog :

```powershell
.\deployment\lot4\automation\Deploy-Lot4.ps1 -Role central
.\deployment\lot4\automation\Deploy-Lot4.ps1 -Role fog-a
.\deployment\lot4\automation\Deploy-Lot4.ps1 -Role fog-b
.\deployment\lot4\automation\Deploy-Lot4.ps1 -Role fog-c
```

Chaque Fog sélectionne son profil Compose sans démarrer les deux autres. Le déploiement Central démarre aussi le monitoring après le Scheduler et Mosquitto. Les commandes de pare-feu et de déploiement ne sont pas des simulations.

`Start-Lot4.ps1 -Role <rôle>` est un alias de compatibilité qui appelle `Deploy-Lot4.ps1`; utiliser `Deploy-Lot4.ps1` dans les nouvelles procédures.

## 6. Gérer et vérifier le monitoring Central

Sur Central, les quatre actions disponibles sont :

```powershell
$monitor = '.\deployment\lot4\core\scripts\Manage-Lot4-Monitoring.ps1'
& $monitor -Action Start -Mode LAN
& $monitor -Action Status
& $monitor -Action Test -Mode LAN
& $monitor -Action Stop
```

`Start`/`Stop` agissent uniquement sur le projet Compose `lot4-physical-central`; `-WhatIf` prévisualise les changements. `Status` et `Test` sont des contrôles. `-Mode Local` sélectionne la simulation locale; `-Mode LAN` utilise la configuration générée pour Central et les Fog.

Les ports de monitoring sont configurés dans le JSON; les valeurs par défaut sont Prometheus (`9090`), Grafana (`3002`) et Blackbox Exporter (`9115`). Ils restent liés à `127.0.0.1`, pas au LAN. MP4 publie également Prometheus sur `9090` et Grafana sur `3002` par défaut sur la même machine : si un port est occupé, Lot 4 refuse le démarrage et ne stoppe ni ne modifie MP4. Les volumes Lot 4 sont conservés à l’arrêt.

## 7. Valider

- `automation\Test-Lot4Preparation.ps1` vérifie le JSON, les fichiers et les profils Compose avec `docker compose config`; il ne démarre pas les conteneurs.
- `core\scripts\Validate-Lot4-Config.ps1` vérifie les fichiers Core, PowerShell, dashboards et Compose; il utilise `promtool` si disponible.
- `core\scripts\Test-Lot4.ps1 -Mode LAN` vérifie les services/targets via le monitoring local; il ne teste pas la connectivité physique vers les Fog.
- `automation\Test-Lot4.ps1` effectue le test LAN réel depuis Central : TCP MQTT, Scheduler et les trois Fog, puis `/health` sur les services HTTP. Il exige `addressesConfirmed=true` et un réseau prêt.

`Test-Lot4Preparation.ps1` et `Validate-Lot4-Config.ps1` sont des validations sans démarrage de services; elles nécessitent Docker/Compose pour les vérifications Compose. Le test Automation est une opération réelle de lecture réseau, sans privilège administrateur. Les validations exécutées jusqu’ici sont statiques ou isolées. Le LAN physique n’a pas été validé; `promtool` n’était pas installé lors du dernier contrôle.

## 8. Arrêter les services

Sur la machine visée, l’arrêt réel est ciblé par rôle :

```powershell
.\deployment\lot4\automation\Stop-Lot4.ps1 -Role central
.\deployment\lot4\automation\Stop-Lot4.ps1 -Role fog-a
```

Utiliser le rôle de chaque PC; `central` arrête les services Central et le monitoring Lot 4, tandis qu’un rôle Fog n’arrête que ce Fog. `all-local-sim` est réservé à la simulation locale. L’arrêt est réel, nécessite l’accès à Docker Engine et préserve les volumes et les conteneurs MP4.
