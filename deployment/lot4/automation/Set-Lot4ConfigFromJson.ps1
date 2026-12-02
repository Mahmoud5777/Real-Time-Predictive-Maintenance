[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][ValidateSet('central','fog-a','fog-b','fog-c')][string]$Role,
  [string]$ConfigPath = (Join-Path $PSScriptRoot 'config\deployment.json'),
  [string]$GeneratedDirectory = (Join-Path $PSScriptRoot 'config\generated')
)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'Validate-DeploymentJson.ps1') -ConfigPath $ConfigPath
$cfg = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json
$outDir = [System.IO.Path]::GetFullPath($GeneratedDirectory)
New-Item -ItemType Directory -Path $outDir -Force | Out-Null
$target = Join-Path $outDir ".env.$Role"
$prefix = [string]$cfg.deployment.dockerComposeProjectPrefix
$managedValues = [ordered]@{
  COMPOSE_PROJECT_NAME = "$prefix-physical-$($Role.Replace('-',''))"
  CENTRAL_IP = [string]$cfg.centralIp
  MQTT_PORT = [string]$cfg.network.mqttPort
  CENTRAL_LAN_IP = [string]$cfg.centralIp
}
if ($Role -eq 'central') {
  $managedValues['FOG_A_IP'] = [string]$cfg.fogAIp
  $managedValues['FOG_B_IP'] = [string]$cfg.fogBIp
  $managedValues['FOG_C_IP'] = [string]$cfg.fogCIp
  $managedValues['FOG_A_PORT'] = [string]$cfg.fogPorts.'fog-a'
  $managedValues['FOG_B_PORT'] = [string]$cfg.fogPorts.'fog-b'
  $managedValues['FOG_C_PORT'] = [string]$cfg.fogPorts.'fog-c'
  $managedValues['SCHEDULER_PORT'] = [string]$cfg.schedulerPort
  $managedValues['PROMETHEUS_PORT'] = [string]$cfg.monitoring.prometheusPort
  $managedValues['GRAFANA_PORT'] = [string]$cfg.monitoring.grafanaPort
  $managedValues['BLACKBOX_PORT'] = [string]$cfg.monitoring.blackboxPort
  $managedValues['PROMETHEUS_CONFIG_FILE'] = 'prometheus-lan.yml'
  $promPath = Join-Path $outDir 'prometheus-lan.yml'
  $promSource = [System.IO.Path]::GetFullPath($promPath).Replace('\','/')
  $managedValues['PROMETHEUS_LAN_CONFIG_PATH'] = $promSource
} else {
  $portKey = $Role
  $envKey = $Role.Replace('-','_').ToUpperInvariant() + '_PORT'
  $managedValues[$envKey] = [string]$cfg.fogPorts.$portKey
}
$renderPrometheus = $false
if ($Role -eq 'central') {
  $template = Join-Path (Split-Path $PSScriptRoot -Parent) 'core\monitoring\prometheus-lan.template.yml'
  $prom = Get-Content -LiteralPath $template -Raw
  $replacements = @{
    '${CENTRAL_LAN_IP}'=[string]$cfg.centralIp; '${FOG_A_IP}'=[string]$cfg.fogAIp; '${FOG_B_IP}'=[string]$cfg.fogBIp; '${FOG_C_IP}'=[string]$cfg.fogCIp;
    ':8100'=[string]":$($cfg.schedulerPort)"; ':8101'=[string]":$($cfg.fogPorts.'fog-a')"; ':8102'=[string]":$($cfg.fogPorts.'fog-b')"; ':8103'=[string]":$($cfg.fogPorts.'fog-c')"; ':1883'=[string]":$($cfg.network.mqttPort)"
  }
  foreach ($key in $replacements.Keys) { $prom = $prom.Replace($key,$replacements[$key]) }
  if ($prom -match '\$\{[A-Z_]+\}') { throw 'Le rendu Prometheus contient encore des variables non remplacées.' }
  $prom = $prom.TrimEnd([char[]]@("`r","`n")) + [Environment]::NewLine
  if (Test-Path -LiteralPath $promPath) {
    $existingProm = [System.IO.File]::ReadAllText($promPath)
    if ($existingProm -cne $prom) {
      $promBackup = "$promPath.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')-$([guid]::NewGuid().ToString('N'))"
      Copy-Item -LiteralPath $promPath -Destination $promBackup -ErrorAction Stop
      Write-Host "Sauvegarde créée: $promBackup" -ForegroundColor Yellow
      $renderPrometheus = $true
    }
  } else {
    $renderPrometheus = $true
  }
}
if ($renderPrometheus) {
  [System.IO.File]::WriteAllText($promPath,$prom,[System.Text.UTF8Encoding]::new($false))
  Write-Host "Configuration Prometheus écrite: $promPath" -ForegroundColor Green
}
if ($Role -eq 'central') {
  $promBytes = [System.Text.UTF8Encoding]::new($false).GetBytes($prom)
  $sha256 = [System.Security.Cryptography.SHA256]::Create()
  try { $managedValues['PROMETHEUS_LAN_CONFIG_SHA256'] = [BitConverter]::ToString($sha256.ComputeHash($promBytes)).Replace('-','').ToLowerInvariant() }
  finally { $sha256.Dispose() }
}
& (Join-Path $PSScriptRoot 'Write-Lot4EnvFile.ps1') -Path $target -ManagedValues $managedValues -UpdateExisting
Write-Host "Configuration préparée pour $Role : $target" -ForegroundColor Green
