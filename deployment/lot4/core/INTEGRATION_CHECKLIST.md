# Checklist — déploiement Lot 4

Suivre le [runbook officiel](../automation/README_DEPLOYMENT.md). À exécuter sur le LAN/VPN réel uniquement lorsque les quatre PC sont prêts.

- [ ] Confirmer les adresses et ports de Central et Fog A/B/C dans `automation/config/deployment.json`; ne confirmer le JSON qu’après vérification.
- [ ] Préparer localement `central`, `fog-a`, `fog-b` ou `fog-c` avec `Set-Lot4ConfigFromJson.ps1`.
- [ ] Exécuter `Install-Lot4.ps1` sur Central puis sur chaque Fog.
- [ ] Examiner le plan `Configure-Firewall.ps1` pour le rôle local; appliquer avec `-Apply` seulement après approbation et depuis une console administrateur.
- [ ] Déployer `Deploy-Lot4.ps1 -Role central` sur Central, puis le rôle Fog correspondant sur chaque Fog.
- [ ] Vérifier le monitoring Central avec `Manage-Lot4-Monitoring.ps1 -Action Status` et `-Action Test -Mode LAN`.
- [ ] Depuis Central, exécuter `automation\Test-Lot4.ps1` pour valider la connectivité réelle et les endpoints `/health`.
- [ ] Vérifier l’accès local aux interfaces de monitoring; ne pas exposer les bindings loopback sur le LAN.
- [ ] Arrêter chaque machine avec `.\deployment\lot4\automation\Stop-Lot4.ps1 -Role <rôle>`; confirmer que les volumes et MP4 restent préservés.
