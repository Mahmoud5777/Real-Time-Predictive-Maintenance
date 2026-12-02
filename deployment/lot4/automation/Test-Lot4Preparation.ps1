[CmdletBinding()]
param([string]$ConfigPath = (Join-Path $PSScriptRoot 'config\deployment.json'))
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
Write-Host '[1/4] Validation du JSON et des dépendances' -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'Validate-DeploymentJson.ps1') -ConfigPath $ConfigPath
Write-Host '[2/4] Analyse syntaxique PowerShell' -ForegroundColor Cyan
$coreRoot = Join-Path $repoRoot 'deployment\lot4\core'
$scripts = @(
  Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.ps1' -File -Recurse
  Get-ChildItem -LiteralPath $coreRoot -Filter '*.ps1' -File -Recurse
)
foreach ($script in $scripts) {
  $tokens=$null; $errors=$null
  [System.Management.Automation.Language.Parser]::ParseFile($script.FullName,[ref]$tokens,[ref]$errors) | Out-Null
  if ($errors.Count) { throw "Syntaxe PowerShell invalide dans $($script.FullName) : $($errors -join '; ')" }
}
Write-Host '[3/4] Vérification des Compose et chemins de build' -ForegroundColor Cyan
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Docker CLI requis pour docker compose config.' }
$cfg = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json
$envNames = @('COMPOSE_PROJECT_NAME','CENTRAL_IP','MQTT_PORT','CENTRAL_LAN_IP','GRAFANA_ADMIN_PASSWORD','FOG_A_IP','FOG_B_IP','FOG_C_IP','SCHEDULER_PORT','PROMETHEUS_PORT','GRAFANA_PORT','BLACKBOX_PORT','FOG_A_PORT','FOG_B_PORT','FOG_C_PORT','PROMETHEUS_CONFIG_FILE','PROMETHEUS_LAN_CONFIG_PATH')
$oldEnv=@{}
foreach ($n in $envNames) { $oldEnv[$n]=[Environment]::GetEnvironmentVariable($n,'Process') }
$fixtureRoot = Join-Path $env:TEMP ('lot4-preparation-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixtureRoot -Force | Out-Null
try {
  $env:COMPOSE_PROJECT_NAME="$($cfg.deployment.dockerComposeProjectPrefix)-validation"
  $env:CENTRAL_IP=[string]$cfg.centralIp; $env:CENTRAL_LAN_IP=[string]$cfg.centralIp; $env:MQTT_PORT=[string]$cfg.network.mqttPort
  $env:FOG_A_IP=[string]$cfg.fogAIp; $env:FOG_B_IP=[string]$cfg.fogBIp; $env:FOG_C_IP=[string]$cfg.fogCIp
  $env:SCHEDULER_PORT=[string]$cfg.schedulerPort; $env:PROMETHEUS_PORT=[string]$cfg.monitoring.prometheusPort; $env:GRAFANA_PORT=[string]$cfg.monitoring.grafanaPort; $env:BLACKBOX_PORT=[string]$cfg.monitoring.blackboxPort
  $env:FOG_A_PORT=[string]$cfg.fogPorts.'fog-a'; $env:FOG_B_PORT=[string]$cfg.fogPorts.'fog-b'; $env:FOG_C_PORT=[string]$cfg.fogPorts.'fog-c'
  $env:GRAFANA_ADMIN_PASSWORD='validation-only'
  $core=Join-Path $repoRoot 'deployment\lot4\core'
  $mp2=Join-Path $repoRoot 'projects\mp2\docker-compose.yml'
  $central=Join-Path $core 'central\docker-compose.lan-central.yml'
  $centralSim=Join-Path $core 'central\docker-compose.central-local-sim.yml'
  $schedulerSim=Join-Path $core 'central\docker-compose.scheduler-lan-sim.yml'
  $fogRemote=Join-Path $core 'fog-node\docker-compose.fog-remote.yml'
  $fogSim=Join-Path $core 'fog-node\docker-compose.fog-local-sim.yml'
  $monitoring=Join-Path $core 'monitoring\docker-compose.monitoring.yml'
  $monitoringLocal=Join-Path $core 'monitoring\docker-compose.monitoring-local.yml'
  $fixtureEnv=Join-Path $fixtureRoot 'monitoring.env'
  $fixturePrometheus=Join-Path $fixtureRoot 'prometheus-lan.yml'
  [System.IO.File]::WriteAllLines($fixtureEnv,@(
    'GRAFANA_ADMIN_USER=validation',
    'GRAFANA_ADMIN_PASSWORD=fixture-only-not-a-real-secret',
    'PROMETHEUS_CONFIG_FILE=prometheus-local.yml',
    'PROMETHEUS_PORT=9090',
    'GRAFANA_PORT=3002',
    'BLACKBOX_PORT=9115'
  ),[System.Text.UTF8Encoding]::new($false))
  [System.IO.File]::WriteAllText($fixturePrometheus,"global:`n  scrape_interval: 15s`n",[System.Text.UTF8Encoding]::new($false))
  $env:PROMETHEUS_LAN_CONFIG_PATH=$fixturePrometheus.Replace('\','/')
  $env:PROMETHEUS_CONFIG_FILE='prometheus-lan.yml'

  docker compose --project-name lot4-physical-central --env-file $fixtureEnv -f $mp2 -f $central config --quiet
  if ($LASTEXITCODE -ne 0) { throw 'docker compose config a échoué pour central LAN + MP2.' }
  docker compose --project-name lot4-physical-central --env-file $fixtureEnv -f $mp2 -f $centralSim config --quiet
  if ($LASTEXITCODE -ne 0) { throw 'docker compose config a échoué pour central local simulation.' }
  docker compose --project-name lot4-physical-central --env-file $fixtureEnv -f $schedulerSim config --quiet
  if ($LASTEXITCODE -ne 0) { throw 'docker compose config a échoué pour le scheduler local simulation.' }
  foreach ($role in @('fog-a','fog-b','fog-c')) {
    docker compose --project-name "lot4-physical-$($role.Replace('-',''))" --env-file $fixtureEnv -f $fogRemote --profile $role config --quiet
    if ($LASTEXITCODE -ne 0) { throw "docker compose config a échoué pour le profil Core $role." }
  }
  docker compose --project-name lot4-physical-central --env-file $fixtureEnv -f $fogSim config --quiet
  if ($LASTEXITCODE -ne 0) { throw 'docker compose config a échoué pour les Fog locaux.' }
  $env:PROMETHEUS_CONFIG_FILE='prometheus-lan.yml'
  docker compose --project-name lot4-physical-central --env-file $fixtureEnv -f $monitoring config --quiet
  if ($LASTEXITCODE -ne 0) { throw 'docker compose config a échoué pour le monitoring LAN.' }
  $env:PROMETHEUS_CONFIG_FILE='prometheus-local.yml'
  docker compose --project-name lot4-physical-central --env-file $fixtureEnv -f $monitoring -f $monitoringLocal config --quiet
  if ($LASTEXITCODE -ne 0) { throw 'docker compose config a échoué pour le monitoring local.' }
} finally {
  foreach ($n in $envNames) { [Environment]::SetEnvironmentVariable($n,$oldEnv[$n],'Process') }
  if (Test-Path -LiteralPath $fixtureRoot) { Remove-Item -LiteralPath $fixtureRoot -Recurse -Force }
}
Write-Host '[4/4] Préparation Lot 4 valide. Aucun conteneur démarré.' -ForegroundColor Green
