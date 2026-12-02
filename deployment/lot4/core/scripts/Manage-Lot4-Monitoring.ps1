[CmdletBinding(SupportsShouldProcess=$true)]
param(
  [Parameter(Mandatory=$true)][ValidateSet('Start','Stop','Status','Test')][string]$Action,
  [ValidateSet('Local','LAN')][string]$Mode = 'LAN',
  [string]$ConfigPath = (Join-Path $PSScriptRoot '..\..\automation\config\deployment.json'),
  [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path
)

$ErrorActionPreference = 'Stop'
$projectName = 'lot4-physical-central'
$core = Join-Path $RepositoryRoot 'deployment\lot4\core'
$monitoringDir = Join-Path $core 'monitoring'
$composeFile = Join-Path $monitoringDir 'docker-compose.monitoring.yml'
$localOverlay = Join-Path $monitoringDir 'docker-compose.monitoring-local.yml'
$monitoringEnv = Join-Path $monitoringDir '.env'
$generatedDir = Join-Path $RepositoryRoot 'deployment\lot4\automation\config\generated'
$generatedEnv = Join-Path $generatedDir '.env.central'
$generatedPrometheus = Join-Path $generatedDir 'prometheus-lan.yml'
$containerNames = [ordered]@{
  prometheus = 'lot4-prometheus'
  grafana = 'lot4-grafana'
  blackbox = 'lot4-blackbox-exporter'
}

function Read-Lot4Config {
  param([Parameter(Mandatory=$true)][string]$Path)
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Configuration JSON introuvable: $Path" }
  try { $value = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json -ErrorAction Stop }
  catch { throw "Configuration JSON invalide: $Path" }
  foreach ($name in @('centralIp','fogAIp','fogBIp','fogCIp','schedulerPort','network','fogPorts','monitoring','deployment')) {
    if ($null -eq $value.PSObject.Properties[$name]) { throw "Clé obligatoire absente du JSON: $name" }
  }
  if ($value.monitoring.enabled -ne $true) { throw 'Le monitoring Lot4 doit être activé dans le JSON.' }
  if ($value.deployment.dockerComposeProjectPrefix -ne 'lot4') { throw 'Le projet Compose du monitoring doit rester lot4-physical-central.' }
  $ports = @(
    [pscustomobject]@{Name='MQTT';Value=$value.network.mqttPort},
    [pscustomobject]@{Name='Scheduler';Value=$value.schedulerPort},
    [pscustomobject]@{Name='Fog A';Value=$value.fogPorts.'fog-a'},
    [pscustomobject]@{Name='Fog B';Value=$value.fogPorts.'fog-b'},
    [pscustomobject]@{Name='Fog C';Value=$value.fogPorts.'fog-c'},
    [pscustomobject]@{Name='Prometheus';Value=$value.monitoring.prometheusPort},
    [pscustomobject]@{Name='Grafana';Value=$value.monitoring.grafanaPort},
    [pscustomobject]@{Name='Blackbox Exporter';Value=$value.monitoring.blackboxPort},
    [pscustomobject]@{Name='MP2 local MQTT binding';Value=1884}
  )
  foreach ($entry in $ports) {
    $port = 0
    if (-not [int]::TryParse([string]$entry.Value,[ref]$port) -or $port -lt 1 -or $port -gt 65535) {
      throw "Port invalide dans le JSON: $($entry.Name)"
    }
  }
  if (@($ports | Group-Object { [int]$_.Value } | Where-Object Count -gt 1).Count) { throw 'Deux services utilisent le même port hôte dans le JSON.' }
  return $value
}

function Read-Lot4Env {
  param([Parameter(Mandatory=$true)][string]$Path)
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Fichier de configuration requis absent: $Path" }
  $values = @{}
  foreach ($line in [System.IO.File]::ReadAllLines($Path)) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') { $values[$matches[1]] = $matches[2] }
  }
  return $values
}

function Get-Lot4FileHash {
  param([Parameter(Mandatory=$true)][string]$Path)
  return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-Lot4GrafanaSecret {
  param([Parameter(Mandatory=$true)][string]$Path)
  $values = Read-Lot4Env -Path $Path
  $password = [string]$values['GRAFANA_ADMIN_PASSWORD']
  if ($password.Length -ge 2 -and (($password[0] -eq '"' -and $password[$password.Length - 1] -eq '"') -or ($password[0] -eq "'" -and $password[$password.Length - 1] -eq "'"))) {
    $password = $password.Substring(1,$password.Length - 2)
  }
  if ([string]::IsNullOrWhiteSpace($password) -or $password -match '^(?i:REPLACE_WITH_)') {
    throw "Secret Grafana absent ou non configuré: variable GRAFANA_ADMIN_PASSWORD requise dans $Path."
  }
}

function Assert-Lot4LanConfig {
  param([Parameter(Mandatory=$true)]$Config)
  if ($Config.addressesConfirmed -ne $true) { throw 'Déploiement LAN refusé: confirmer les adresses dans deployment.json avant de générer la configuration.' }
  foreach ($entry in @(
    @('CentralIP',$Config.centralIp),@('FogAIP',$Config.fogAIp),@('FogBIP',$Config.fogBIp),@('FogCIP',$Config.fogCIp)
  )) {
    $parsed = $null
    if (-not [Net.IPAddress]::TryParse([string]$entry[1],[ref]$parsed) -or $parsed.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) {
      throw "$($entry[0]) doit être une adresse IPv4 valide."
    }
  }
  if (-not (Test-Path -LiteralPath $generatedPrometheus -PathType Leaf)) {
    throw "Configuration Prometheus LAN générée absente: $generatedPrometheus. Relancer Set-Lot4ConfigFromJson.ps1 -Role central."
  }
  $actualGeneratedPath = [System.IO.Path]::GetFullPath($generatedPrometheus).Replace('\','/')
  $settings = Read-Lot4Env -Path $generatedEnv
  $expected = @{
    COMPOSE_PROJECT_NAME = $projectName
    CENTRAL_IP = [string]$Config.centralIp
    CENTRAL_LAN_IP = [string]$Config.centralIp
    MQTT_PORT = [string]$Config.network.mqttPort
    FOG_A_IP = [string]$Config.fogAIp
    FOG_B_IP = [string]$Config.fogBIp
    FOG_C_IP = [string]$Config.fogCIp
    FOG_A_PORT = [string]$Config.fogPorts.'fog-a'
    FOG_B_PORT = [string]$Config.fogPorts.'fog-b'
    FOG_C_PORT = [string]$Config.fogPorts.'fog-c'
    SCHEDULER_PORT = [string]$Config.schedulerPort
    PROMETHEUS_PORT = [string]$Config.monitoring.prometheusPort
    GRAFANA_PORT = [string]$Config.monitoring.grafanaPort
    BLACKBOX_PORT = [string]$Config.monitoring.blackboxPort
    PROMETHEUS_CONFIG_FILE = 'prometheus-lan.yml'
    PROMETHEUS_LAN_CONFIG_PATH = $actualGeneratedPath
  }
  foreach ($key in $expected.Keys) {
    if (-not $settings.ContainsKey($key) -or $settings[$key] -cne $expected[$key]) {
      throw "Configuration LAN générée obsolète (variable $key). Relancer Set-Lot4ConfigFromJson.ps1 -Role central."
    }
  }
  $hash = Get-Lot4FileHash -Path $generatedPrometheus
  if (-not $settings.ContainsKey('PROMETHEUS_LAN_CONFIG_SHA256') -or $settings.PROMETHEUS_LAN_CONFIG_SHA256 -cne $hash) {
    throw 'Le rendu Prometheus LAN ne correspond pas au JSON courant. Le régénérer avec Set-Lot4ConfigFromJson.ps1 -Role central.'
  }
}

function Assert-Lot4PortAvailable {
  param(
    [Parameter(Mandatory=$true)][int]$Port,
    [Parameter(Mandatory=$true)][string]$ExpectedContainer
  )
  $owners = @(& docker ps --filter "publish=$Port" --format '{{.Names}}' 2>$null | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) })
  if ($LASTEXITCODE -ne 0) { throw "Impossible de vérifier l'occupation du port TCP $Port; aucun conteneur n'a été démarré." }
  $otherOwners = @($owners | Where-Object { $_ -ne $ExpectedContainer })
  if ($otherOwners.Count) {
    throw "Port TCP $Port déjà publié par un autre conteneur ($($otherOwners -join ', ')); Lot4 n'a rien arrêté ni modifié."
  }
  if (-not (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue)) {
    throw "Impossible de vérifier le port TCP $Port (Get-NetTCPConnection indisponible); aucun conteneur n'a été démarré."
  }
  try {
    $listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop | Where-Object {
      $_.LocalAddress -in @('127.0.0.1','0.0.0.0','::1','::')
    })
  } catch {
    throw "Impossible de vérifier le port TCP $Port; aucun conteneur n'a été démarré."
  }
  if ($listeners.Count -and $owners -notcontains $ExpectedContainer) {
    $processIds = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
    throw "Port TCP $Port déjà utilisé par une autre application (PID $processIds); Lot4 n'a rien arrêté ni modifié."
  }
}

function Get-Lot4ContainerStatus {
  foreach ($entry in $containerNames.GetEnumerator()) {
    $inspection = & docker inspect --format '{{.State.Status}}|{{index .Config.Labels "com.docker.compose.project"}}' $entry.Value 2>$null
    if ($LASTEXITCODE -ne 0) {
      $state = 'absent'
      $project = ''
    } else {
      $parts = ([string]$inspection).Trim().Split('|',2)
      $state = $parts[0]
      $project = if ($parts.Count -gt 1) { $parts[1] } else { '' }
      if (-not $project) { $project = 'inconnu' }
    }
    [pscustomobject]@{ Service=$entry.Key; Container=$entry.Value; State=$state; Project=$project }
  }
}

function Invoke-Lot4HealthCheck {
  param([Parameter(Mandatory=$true)][string]$Name,[Parameter(Mandatory=$true)][string]$Uri,[Parameter(Mandatory=$true)][AllowEmptyCollection()][System.Collections.Generic.List[string]]$Failures)
  try {
    $null = Invoke-RestMethod -Uri $Uri -TimeoutSec 5 -ErrorAction Stop
    Write-Host "HTTP PASS: $Name"
  } catch {
    Write-Host "HTTP FAIL: $Name"
    $Failures.Add("http:$Name")
  }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Docker CLI introuvable.' }
if (-not (Test-Path -LiteralPath $composeFile -PathType Leaf)) { throw "Compose monitoring introuvable: $composeFile" }

if ($Action -eq 'Status') {
  return Get-Lot4ContainerStatus
}

if ($Action -eq 'Stop') {
  $foreignContainers = @(Get-Lot4ContainerStatus | Where-Object { $_.State -ne 'absent' -and $_.Project -ne $projectName })
  if ($foreignContainers.Count) {
    throw "Arrêt refusé: un conteneur Lot4 appartient à un autre projet Compose ($($foreignContainers.Project -join ', ')); aucun conteneur n'a été arrêté."
  }
  $composeArgs = @('compose','--project-name',$projectName,'-f',$composeFile)
  $names = @('GRAFANA_ADMIN_PASSWORD','PROMETHEUS_CONFIG_FILE','PROMETHEUS_LAN_CONFIG_PATH','COMPOSE_PROJECT_NAME')
  $old = @{}
  foreach ($name in $names) { $old[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
  try {
    [Environment]::SetEnvironmentVariable('GRAFANA_ADMIN_PASSWORD','lot4-compose-stop-only','Process')
    [Environment]::SetEnvironmentVariable('PROMETHEUS_CONFIG_FILE','prometheus-local.yml','Process')
    [Environment]::SetEnvironmentVariable('PROMETHEUS_LAN_CONFIG_PATH',(Join-Path $monitoringDir 'prometheus-local.yml'),'Process')
    [Environment]::SetEnvironmentVariable('COMPOSE_PROJECT_NAME',$projectName,'Process')
    if ($PSCmdlet.ShouldProcess("Compose $projectName (Prometheus, Grafana, Blackbox Exporter)",'Stop')) {
      $null = & docker @composeArgs stop prometheus grafana blackbox-exporter 2>$null
      if ($LASTEXITCODE -ne 0) { throw 'Échec de l’arrêt ciblé du monitoring Lot4; aucun autre projet n’a été arrêté.' }
    }
  } finally {
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$old[$name],'Process') }
  }
  return
}

$config = Read-Lot4Config -Path $ConfigPath
$prometheusPort = [int]$config.monitoring.prometheusPort
$grafanaPort = [int]$config.monitoring.grafanaPort
$blackboxPort = [int]$config.monitoring.blackboxPort
$lanMode = $Mode -eq 'LAN'
if ($lanMode) { Assert-Lot4LanConfig -Config $config }

if ($Action -eq 'Start') {
  Assert-Lot4GrafanaSecret -Path $monitoringEnv
  $foreignContainers = @(Get-Lot4ContainerStatus | Where-Object { $_.State -ne 'absent' -and $_.Project -ne $projectName })
  if ($foreignContainers.Count) {
    throw "Démarrage refusé: un conteneur Lot4 appartient à un autre projet Compose ($($foreignContainers.Project -join ', ')); aucun autre projet n'a été modifié."
  }
  $envNames = @(
    'COMPOSE_PROJECT_NAME','PROMETHEUS_PORT','GRAFANA_PORT','BLACKBOX_PORT',
    'PROMETHEUS_CONFIG_FILE','PROMETHEUS_LAN_CONFIG_PATH','CENTRAL_LAN_IP',
    'FOG_A_IP','FOG_B_IP','FOG_C_IP','MQTT_PORT','SCHEDULER_PORT',
    'FOG_A_PORT','FOG_B_PORT','FOG_C_PORT','GRAFANA_ADMIN_USER','GRAFANA_ADMIN_PASSWORD'
  )
  $oldEnvironment = @{}
  foreach ($name in $envNames) { $oldEnvironment[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
  try {
    [Environment]::SetEnvironmentVariable('COMPOSE_PROJECT_NAME',$projectName,'Process')
    [Environment]::SetEnvironmentVariable('PROMETHEUS_PORT',[string]$prometheusPort,'Process')
    [Environment]::SetEnvironmentVariable('GRAFANA_PORT',[string]$grafanaPort,'Process')
    [Environment]::SetEnvironmentVariable('BLACKBOX_PORT',[string]$blackboxPort,'Process')
    [Environment]::SetEnvironmentVariable('PROMETHEUS_CONFIG_FILE',$(if($lanMode){'prometheus-lan.yml'}else{'prometheus-local.yml'}),'Process')
    $lanConfigPath = if ($lanMode) { [System.IO.Path]::GetFullPath($generatedPrometheus).Replace('\','/') } else { Join-Path $monitoringDir 'prometheus-local.yml' }
    [Environment]::SetEnvironmentVariable('PROMETHEUS_LAN_CONFIG_PATH',$lanConfigPath,'Process')
    foreach ($name in @('GRAFANA_ADMIN_USER','GRAFANA_ADMIN_PASSWORD')) { [Environment]::SetEnvironmentVariable($name,$null,'Process') }
    if ($lanMode) {
      foreach ($entry in @(
        @('CENTRAL_LAN_IP',$config.centralIp),@('FOG_A_IP',$config.fogAIp),@('FOG_B_IP',$config.fogBIp),@('FOG_C_IP',$config.fogCIp),
        @('MQTT_PORT',$config.network.mqttPort),@('SCHEDULER_PORT',$config.schedulerPort),
        @('FOG_A_PORT',$config.fogPorts.'fog-a'),@('FOG_B_PORT',$config.fogPorts.'fog-b'),@('FOG_C_PORT',$config.fogPorts.'fog-c')
      )) { [Environment]::SetEnvironmentVariable($entry[0],[string]$entry[1],'Process') }
    } elseif (-not $WhatIfPreference) {
      $null = & docker network inspect lot4-sim-network 2>$null
      if ($LASTEXITCODE -ne 0) { throw 'Réseau lot4-sim-network absent; démarrer la simulation Fog avant le monitoring local.' }
    }
    $composeArgs = @('compose','--project-name',$projectName)
    if ($lanMode) { $composeArgs += @('--env-file',$generatedEnv) }
    $composeArgs += @('--env-file',$monitoringEnv,'-f',$composeFile)
    if (-not $lanMode) { $composeArgs += @('-f',$localOverlay) }
    $null = & docker @composeArgs config --quiet 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Configuration Compose monitoring invalide; sortie masquée pour protéger les variables sensibles.' }
    if (-not $WhatIfPreference) {
      Assert-Lot4PortAvailable -Port $prometheusPort -ExpectedContainer $containerNames.prometheus
      Assert-Lot4PortAvailable -Port $grafanaPort -ExpectedContainer $containerNames.grafana
      Assert-Lot4PortAvailable -Port $blackboxPort -ExpectedContainer $containerNames.blackbox
    }
    if ($PSCmdlet.ShouldProcess("Compose $projectName (Prometheus, Grafana, Blackbox Exporter)",'Start')) {
      $null = & docker @composeArgs up -d 2>$null
      if ($LASTEXITCODE -ne 0) { throw 'Échec du démarrage du monitoring Lot4; aucun autre projet n’a été arrêté.' }
      Write-Host "Monitoring Lot4 démarré ($Mode), projet $projectName."
    }
  } finally {
    foreach ($name in $envNames) { [Environment]::SetEnvironmentVariable($name,$oldEnvironment[$name],'Process') }
  }
  return
}

$failures = New-Object 'System.Collections.Generic.List[string]'
$states = @(Get-Lot4ContainerStatus)
foreach ($state in $states) {
  if ($state.State -ne 'running') { Write-Host "CONTENEUR FAIL: $($state.Service) ($($state.State))"; $failures.Add("container:$($state.Service)") }
  else { Write-Host "CONTENEUR PASS: $($state.Service)" }
}
Invoke-Lot4HealthCheck -Name 'Prometheus' -Uri "http://127.0.0.1:$prometheusPort/-/healthy" -Failures $failures
Invoke-Lot4HealthCheck -Name 'Grafana' -Uri "http://127.0.0.1:$grafanaPort/api/health" -Failures $failures
Invoke-Lot4HealthCheck -Name 'Blackbox Exporter' -Uri "http://127.0.0.1:$blackboxPort/-/healthy" -Failures $failures

if ($Mode -eq 'Local') {
  foreach ($endpoint in @(
    @('Scheduler simulation','http://127.0.0.1:8110/health'),
    @('Fog A simulation','http://127.0.0.1:8201/health'),
    @('Fog B simulation','http://127.0.0.1:8202/health'),
    @('Fog C simulation','http://127.0.0.1:8203/health')
  )) { Invoke-Lot4HealthCheck -Name $endpoint[0] -Uri $endpoint[1] -Failures $failures }
}

try {
  $targetResponse = Invoke-RestMethod -Uri "http://127.0.0.1:$prometheusPort/api/v1/targets?state=active" -TimeoutSec 10 -ErrorAction Stop
  if ($targetResponse.status -ne 'success') { throw 'Prometheus API status non-success.' }
  $activeTargets = @($targetResponse.data.activeTargets)
  if ($Mode -eq 'Local') {
    $expectedJobs = @('prometheus','lot4-scheduler','lot4-fog-nodes','lot4-health','lot4-mqtt')
    $expectedInstances = @{
      'prometheus' = @('localhost:9090')
      'lot4-scheduler' = @('mp2-scheduler-lan-sim:8000')
      'lot4-fog-nodes' = @('mp2-fog-a-lan-sim:8001','mp2-fog-b-lan-sim:8002','mp2-fog-c-lan-sim:8003')
      'lot4-health' = @('http://mp2-scheduler-lan-sim:8000/health','http://mp2-fog-a-lan-sim:8001/health','http://mp2-fog-b-lan-sim:8002/health','http://mp2-fog-c-lan-sim:8003/health')
      'lot4-mqtt' = @('lot4-sim-mosquitto:1883')
    }
  } else {
    $expectedJobs = @('prometheus','mp2-scheduler','mp2-fog-nodes','mp2-health','mp2-mqtt')
    $expectedInstances = @{
      'prometheus' = @('localhost:9090')
      'mp2-scheduler' = @("$($config.centralIp):$($config.schedulerPort)")
      'mp2-fog-nodes' = @("$($config.fogAIp):$($config.fogPorts.'fog-a')","$($config.fogBIp):$($config.fogPorts.'fog-b')","$($config.fogCIp):$($config.fogPorts.'fog-c')")
      'mp2-health' = @("http://$($config.centralIp):$($config.schedulerPort)/health","http://$($config.fogAIp):$($config.fogPorts.'fog-a')/health","http://$($config.fogBIp):$($config.fogPorts.'fog-b')/health","http://$($config.fogCIp):$($config.fogPorts.'fog-c')/health")
      'mp2-mqtt' = @("$($config.centralIp):$($config.network.mqttPort)")
    }
  }
  foreach ($job in $expectedJobs) {
    $jobTargets = @($activeTargets | Where-Object { $_.labels.job -eq $job })
    if (-not $jobTargets.Count) { Write-Host "TARGET FAIL: aucun target pour $job"; $failures.Add("target-missing:$job"); continue }
    $instances = @($jobTargets | ForEach-Object { [string]$_.labels.instance })
    $missingInstances = @($expectedInstances[$job] | Where-Object { $instances -notcontains $_ })
    if ($missingInstances.Count) {
      Write-Host "TARGET FAIL: adresses inattendues ou absentes pour $job"
      $failures.Add("target-config:$job")
    }
    $down = @($jobTargets | Where-Object { $_.health -ne 'up' })
    if ($down.Count) { Write-Host "TARGET FAIL: $job ($($down.Count)/$($jobTargets.Count) indisponible(s))"; $failures.Add("target-down:$job") }
    else { Write-Host "TARGET PASS: $job ($($jobTargets.Count))" }
  }
} catch {
  Write-Host 'TARGET FAIL: API Prometheus indisponible ou invalide.'
  $failures.Add('prometheus-targets')
}

if ($failures.Count) { throw "Vérification monitoring Lot4 échouée: $($failures -join ', ')" }
Write-Host "Vérification monitoring Lot4 réussie ($Mode)."
