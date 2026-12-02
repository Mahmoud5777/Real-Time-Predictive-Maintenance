[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][ValidateSet('central','fog-a','fog-b','fog-c')][string]$Role,
  [string]$ConfigPath = (Join-Path $PSScriptRoot 'config\deployment.json'),
  [switch]$GenerateEnv
)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'Validate-DeploymentJson.ps1') -ConfigPath $ConfigPath
$cfg = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json
if (-not $cfg.addressesConfirmed) { throw 'Les adresses deployment.json sont des exemples/non confirmées. Confirmer les quatre IPv4 avant tout déploiement.' }
$expectedIP = switch ($Role) { central {$cfg.centralIp} 'fog-a' {$cfg.fogAIp} 'fog-b' {$cfg.fogBIp} 'fog-c' {$cfg.fogCIp} }
$localIPs = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -ExpandProperty IPAddress)
if ($localIPs -notcontains [string]$expectedIP) { throw "Ce PC ne possède pas l'adresse attendue pour $Role ($expectedIP). Exécution locale uniquement." }
if ($GenerateEnv) { & (Join-Path $PSScriptRoot 'Set-Lot4ConfigFromJson.ps1') -Role $Role -ConfigPath $ConfigPath }
$envPath = Join-Path $PSScriptRoot "config\generated\.env.$Role"
if (-not (Test-Path -LiteralPath $envPath -PathType Leaf)) { throw "Configuration de rôle absente: $envPath. Relancer avec -GenerateEnv." }
$generatedSettings = @{}
foreach ($line in Get-Content -LiteralPath $envPath) {
  if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') { $generatedSettings[$matches[1]] = $matches[2] }
}
$expectedSettings = @{
  COMPOSE_PROJECT_NAME = "$($cfg.deployment.dockerComposeProjectPrefix)-physical-$($Role.Replace('-',''))"
  CENTRAL_IP = [string]$cfg.centralIp
  CENTRAL_LAN_IP = [string]$cfg.centralIp
  MQTT_PORT = [string]$cfg.network.mqttPort
}
if ($Role -eq 'central') {
  $expectedSettings['FOG_A_IP'] = [string]$cfg.fogAIp
  $expectedSettings['FOG_B_IP'] = [string]$cfg.fogBIp
  $expectedSettings['FOG_C_IP'] = [string]$cfg.fogCIp
  $expectedSettings['FOG_A_PORT'] = [string]$cfg.fogPorts.'fog-a'
  $expectedSettings['FOG_B_PORT'] = [string]$cfg.fogPorts.'fog-b'
  $expectedSettings['FOG_C_PORT'] = [string]$cfg.fogPorts.'fog-c'
  $expectedSettings['SCHEDULER_PORT'] = [string]$cfg.schedulerPort
  $expectedSettings['PROMETHEUS_PORT'] = [string]$cfg.monitoring.prometheusPort
  $expectedSettings['GRAFANA_PORT'] = [string]$cfg.monitoring.grafanaPort
  $expectedSettings['BLACKBOX_PORT'] = [string]$cfg.monitoring.blackboxPort
  $expectedSettings['PROMETHEUS_CONFIG_FILE'] = 'prometheus-lan.yml'
  $expectedSettings['PROMETHEUS_LAN_CONFIG_PATH'] = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'config\generated\prometheus-lan.yml')).Replace('\','/')
  $generatedPrometheus = Join-Path $PSScriptRoot 'config\generated\prometheus-lan.yml'
  if (-not (Test-Path -LiteralPath $generatedPrometheus -PathType Leaf)) {
    throw 'Configuration Prometheus LAN générée absente. Relancer avec -GenerateEnv.'
  }
  $expectedSettings['PROMETHEUS_LAN_CONFIG_SHA256'] = (Get-FileHash -LiteralPath $generatedPrometheus -Algorithm SHA256).Hash.ToLowerInvariant()
}
else {
  $portKey = $Role.Replace('-','_').ToUpperInvariant() + '_PORT'
  $expectedSettings[$portKey] = [string]$cfg.fogPorts.$Role
}
foreach ($key in $expectedSettings.Keys) {
  if (-not $generatedSettings.ContainsKey($key) -or $generatedSettings[$key] -cne $expectedSettings[$key]) {
    throw "La configuration générée pour $Role ne correspond pas au JSON actuel. Relancer avec -GenerateEnv."
  }
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Docker CLI introuvable.' }

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$core = Join-Path $repoRoot 'deployment\lot4\core'
$composeVariables = @(
  'COMPOSE_PROJECT_NAME','CENTRAL_IP','CENTRAL_LAN_IP','MQTT_PORT','SCHEDULER_PORT',
  'FOG_A_IP','FOG_B_IP','FOG_C_IP','FOG_A_PORT','FOG_B_PORT','FOG_C_PORT',
  'PROMETHEUS_PORT','GRAFANA_PORT','BLACKBOX_PORT','PROMETHEUS_CONFIG_FILE',
  'PROMETHEUS_LAN_CONFIG_PATH','GRAFANA_ADMIN_USER','GRAFANA_ADMIN_PASSWORD'
)
$oldEnvironment = @{}
foreach ($name in $composeVariables) { $oldEnvironment[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
try {
  foreach ($key in $expectedSettings.Keys) {
    [Environment]::SetEnvironmentVariable($key,[string]$expectedSettings[$key],'Process')
  }
  if ($Role -eq 'central') {
    $mp2Compose = Join-Path $repoRoot 'projects\mp2\docker-compose.yml'
    $centralCompose = Join-Path $core 'central\docker-compose.lan-central.yml'
    $centralArgs = @('--project-name',$expectedSettings['COMPOSE_PROJECT_NAME'],'--env-file',$envPath,'-f',$mp2Compose,'-f',$centralCompose)
    & docker compose @centralArgs config --quiet
    if ($LASTEXITCODE -ne 0) { throw 'La configuration Compose Core Central est invalide.' }

    & docker compose @centralArgs up -d --build mosquitto scheduler
    if ($LASTEXITCODE -ne 0) { throw 'Échec du déploiement Core Central.' }
    $monitoringManager = Join-Path $core 'scripts\Manage-Lot4-Monitoring.ps1'
    & $monitoringManager -Action Start -Mode LAN -ConfigPath $ConfigPath -RepositoryRoot $repoRoot
  } else {
    $fogCompose = Join-Path $core 'fog-node\docker-compose.fog-remote.yml'
    $fogArgs = @('--project-name',$expectedSettings['COMPOSE_PROJECT_NAME'],'--env-file',$envPath,'-f',$fogCompose,'--profile',$Role)
    & docker compose @fogArgs config --quiet
    if ($LASTEXITCODE -ne 0) { throw "La configuration Compose Core $Role est invalide." }
    & docker compose @fogArgs up -d --build $Role
    if ($LASTEXITCODE -ne 0) { throw "Échec du déploiement Core $Role." }
  }
} finally {
  foreach ($name in $composeVariables) {
    [Environment]::SetEnvironmentVariable($name,$oldEnvironment[$name],'Process')
  }
}
Write-Host "Déploiement Core terminé pour le rôle $Role." -ForegroundColor Green
