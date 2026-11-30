## Usage by MP2 (inference)
```python
from src.inference import Predictor          # needs mp1-simulator on PYTHONPATH
p = Predictor()                              # loads models/mp1_model.joblib
out = p.predict(sensor_payload)              # -> machine_id, timestamp, risk_score, anomaly,
                                             #    predicted_fault, severity, model_version
```
Stateful (one buffer per machine): the first 300 s per machine return risk 0 / NONE (warm-up).
`build_prediction_result(out, "FOG_A")` adds `message_id` and `fog_id` for `fog/{fog_id}/predictions`.
Process-level alternative: `python -m src.inference --stdin` (JSON lines in, predictions out).
Pinned versions (the model is a pickle): see `requirements.txt`.

# MP1 - Industrial Simulation and AI-Based Predictive Maintenance

Responsable : Member 1 - Branche : `mp1/simulator`

## Perimetre
- Simuler 12 machines (zones A/B/C) produisant une mesure/seconde au format `contracts/DATA_CONTRACT.md` section 1.
- Modeliser normal, usure de roulement, surchauffe, desequilibre mecanique, surcharge electrique.
- Pretraitement + features (moyennes glissantes, RMS vibration, tendance temperature).
- Detection par seuils (baseline) puis modele Scikit-learn.
- Evaluation : precision, recall, F1, matrice de confusion, taux de fausses alarmes, latence de detection.

## Livrables
- Simulateur executable + jeux d echantillons (`data/samples/`).
- Document des scenarios de defaillance.
- Modele entraine + interface d inference `predict(machine_id, readings) -> risk_score, anomaly, predicted_fault, model_version`.
- Tests pytest, rapport d evaluation avec limites.

## Interface vers les autres
- Publie MQTT `fog/{zone}/sensor/{machine_id}` (MP2 consomme).
- Expose un module importable par MP2 pour la partie ML.
- Peut etre testu hors ligne en ecrivant des JSON sur disque (MP2 relit les fichiers).

## Démarrage
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m src.simulator --machines 12 --duration 60 --out data/samples/
pytest -q
```

## Atelier de simulation interactif

L’atelier est une page MP1 indépendante. Choisissez une machine de la zone A, B ou C, puis réglez sa charge, son état et ses capteurs. **Publier la mesure** envoie une mesure au broker MQTT via le topic MP1 habituel. **Démarrer le flux** publie environ une mesure par seconde pour chacune des douze machines. Les capteurs automatiques varient autour de la charge réglée et une valeur saisie manuellement reste fixe. Le flux démarre en pause au lancement de l’atelier.

### Tester sur quatre PC avec le broker de l’équipe

Utilisez le [déploiement Lot 4](../../../deployment/lot4/core/README.md) pour démarrer le broker MQTT et le scheduler MP2 sur le PC central, puis un seul Fog sur chacun des trois autres PC. Démarrez MP3 sur le central avec la configuration MQTT de l’équipe. Le [Compose d’intégration MP3–MP2](../../mp3/mp3-cloud/docker-compose.mp2-integration.yml) raccorde l’ingestion au réseau Docker de MP2. Vérifiez la connectivité sur Radmin et la présence des trois Fogs dans **Surveillance Fog**.

Depuis `projects/mp1/simulator`, dans PowerShell, utilisez Python 3.12 ou 3.13 et remplacez les adresses ci-dessous par les valeurs de votre déploiement.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-factory.txt
$env:MP1_MQTT_HOST = '127.0.0.1'
$env:MP1_MQTT_PORT = '1883'
$env:MP1_DASHBOARD_URL = 'http://localhost:5173/'
.\.venv\Scripts\python.exe -m uvicorn src.factory_app:app --host 127.0.0.1 --port 8090
```

Ouvrez [l’atelier](http://127.0.0.1:8090/). Si votre broker exige une authentification, renseignez `MP1_MQTT_USER` et `MP1_MQTT_PASSWORD` dans le terminal de lancement. L’atelier est prévu pour une utilisation locale. Les réglages sont conservés pendant la session du serveur.

Le dashboard doit lire le backend MP3 dont le worker d’ingestion est abonné au même broker. Après publication, le lien **Voir la machine dans le dashboard** ouvre sa dernière mesure et son historique. La page **Machines** interroge MP3 toutes les deux secondes pour la machine affichée. La page **Simulation de routage** du dashboard est facultative et sert aux essais locaux de scheduling.

Sur le PC central, ouvrez un second terminal dans `projects/mp4/frontend`. Utilisez le port publié par l’API MP3 du central, par exemple 8000.

```powershell
npm ci
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000'
npm run dev -- --host localhost --port 5173 --strictPort
```

Dans l’Atelier, publiez une température distinctive pour une machine, puis vérifiez sa valeur et son horodatage dans **Machines**. Les décisions de **Simulation de routage** sont consignées dans **Migrations simulées**. Vérifiez les transferts effectués par le scheduler MP2 dans **Migrations réelles**.

### Vérifier avec une pile MP3 locale

Depuis `projects/mp3/mp3-cloud`, démarrez le laboratoire sur des ports séparés.

```powershell
$env:MP3_LAB_MQTT_PORT = '11884'
$env:MP3_LAB_API_PORT = '18100'
$env:MP3_LAB_INGEST_PORT = '18101'
$env:MP3_LAB_SUPERVISION_PORT = '18103'
docker compose -p mp1-factory-lab -f docker-compose.lab.yml up -d --build --wait db mosquitto api ingest supervision
```

Démarrez l’atelier avec `MP1_MQTT_PORT=11884` et `MP1_DASHBOARD_URL=http://localhost:5173/`. Dans un autre terminal, depuis `projects/mp4/frontend`, lancez le dashboard.

```powershell
npm ci
$env:VITE_API_BASE_URL = 'http://127.0.0.1:18100'
npm run dev -- --host localhost --port 5173 --strictPort
```

Dans l’atelier, sélectionnez M01 et cliquez sur **Voir M01 dans le dashboard**. Laissez les deux onglets ouverts. Démarrez le flux pour voir évoluer les mesures automatiques, puis saisissez une température et cliquez sur **Publier la mesure**. La température apparaît dans **Machines** et le flux continue à faire varier les capteurs laissés en mode automatique. Pour arrêter le laboratoire, réutilisez les mêmes variables de ports et exécutez `docker compose -p mp1-factory-lab -f docker-compose.lab.yml down`.
