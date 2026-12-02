[CmdletBinding(SupportsShouldProcess=$true,ConfirmImpact='High')]
param(
  [Parameter(Mandatory=$true)][ValidateSet('central','fog-a','fog-b','fog-c')][string]$Role,
  [string]$ConfigPath = (Join-Path $PSScriptRoot '..\..\automation\config\deployment.json'),
  [switch]$Apply
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) { throw "Configuration deployment.json introuvable: $ConfigPath" }
try {
  $cfg = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json -ErrorAction Stop
} catch {
  throw 'Configuration deployment.json invalide.'
}
if ($null -eq $cfg.network -or $null -eq $cfg.roles -or $null -eq $cfg.fogPorts -or $null -eq $cfg.monitoring) {
  throw 'deployment.json ne contient pas les sections réseau, rôles, ports Fog et monitoring requises.'
}
if ([string]$cfg.network.mqttProtocol -ne 'tcp') { throw 'Le pare-feu Lot 4 ne prend en charge que MQTT/TCP.' }
if ($cfg.monitoring.enabled -ne $true) { throw 'Le monitoring Core doit rester activé.' }

$subnetMatch = [regex]::Match([string]$cfg.network.subnetCidr,'^(?<ip>(?:\d{1,3}\.){3}\d{1,3})/(?<prefix>0|[1-9]|[12]\d|3[0-2])$')
if (-not $subnetMatch.Success) { throw 'network.subnetCidr doit être un réseau IPv4/CIDR valide.' }
$networkAddress = $null
if (-not [Net.IPAddress]::TryParse($subnetMatch.Groups['ip'].Value,[ref]$networkAddress) -or $networkAddress.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) {
  throw 'network.subnetCidr doit être un réseau IPv4/CIDR valide.'
}
$prefixLength = [int]$subnetMatch.Groups['prefix'].Value

function ConvertTo-Lot4IPv4 {
  param([string]$Name,[object]$Value)
  $address = $null
  if ([string]::IsNullOrWhiteSpace([string]$Value) -or -not [Net.IPAddress]::TryParse([string]$Value,[ref]$address) -or $address.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) {
    throw "Adresse IPv4 invalide pour $Name."
  }
  return $address
}
function Test-Lot4AddressInSubnet {
  param([Net.IPAddress]$Address,[Net.IPAddress]$Network,[int]$Prefix)
  $addressBytes = $Address.GetAddressBytes()
  $networkBytes = $Network.GetAddressBytes()
  $fullBytes = [math]::Floor($Prefix / 8)
  for ($i=0; $i -lt $fullBytes; $i++) {
    if ($addressBytes[$i] -ne $networkBytes[$i]) { return $false }
  }
  $remainingBits = $Prefix % 8
  if ($remainingBits -gt 0) {
    $mask = 256 - (1 -shl (8-$remainingBits))
    if (($addressBytes[$fullBytes] -band $mask) -ne ($networkBytes[$fullBytes] -band $mask)) { return $false }
  }
  return $true
}
function ConvertTo-Lot4Port {
  param([string]$Name,[object]$Value)
  $port = 0
  if (-not [int]::TryParse([string]$Value,[ref]$port) -or $port -lt 1 -or $port -gt 65535) {
    throw "Port invalide dans deployment.json: $Name."
  }
  return $port
}

$addresses = [ordered]@{
  central = ConvertTo-Lot4IPv4 'centralIp' $cfg.centralIp
  'fog-a' = ConvertTo-Lot4IPv4 'fogAIp' $cfg.fogAIp
  'fog-b' = ConvertTo-Lot4IPv4 'fogBIp' $cfg.fogBIp
  'fog-c' = ConvertTo-Lot4IPv4 'fogCIp' $cfg.fogCIp
}
$seenAddresses = @{}
foreach ($entry in $addresses.GetEnumerator()) {
  $addressText = $entry.Value.ToString()
  if ($seenAddresses.ContainsKey($addressText)) { throw 'Les adresses des quatre rôles doivent être distinctes.' }
  if (-not (Test-Lot4AddressInSubnet $entry.Value $networkAddress $prefixLength)) { throw "L’adresse du rôle $($entry.Key) est hors du sous-réseau déclaré." }
  $seenAddresses[$addressText] = $entry.Key
  if ($null -eq $cfg.roles.PSObject.Properties[$entry.Key]) { throw "Rôle absent dans deployment.json: $($entry.Key)." }
}
if ($cfg.roles.central.host -ne 'central' -or $cfg.roles.'fog-a'.host -ne 'fog-a' -or $cfg.roles.'fog-b'.host -ne 'fog-b' -or $cfg.roles.'fog-c'.host -ne 'fog-c') {
  throw 'Les hôtes déclarés dans deployment.json ne correspondent pas aux quatre rôles Lot 4.'
}
foreach ($fog in @('fog-a','fog-b','fog-c')) {
  if ($cfg.roles.$fog.fogId -ne $fog) { throw "fogId invalide dans deployment.json pour $fog." }
}

$portValues = [ordered]@{
  mqtt = ConvertTo-Lot4Port 'network.mqttPort' $cfg.network.mqttPort
  scheduler = ConvertTo-Lot4Port 'schedulerPort' $cfg.schedulerPort
  'fog-a' = ConvertTo-Lot4Port 'fogPorts.fog-a' $cfg.fogPorts.'fog-a'
  'fog-b' = ConvertTo-Lot4Port 'fogPorts.fog-b' $cfg.fogPorts.'fog-b'
  'fog-c' = ConvertTo-Lot4Port 'fogPorts.fog-c' $cfg.fogPorts.'fog-c'
  prometheus = ConvertTo-Lot4Port 'monitoring.prometheusPort' $cfg.monitoring.prometheusPort
  grafana = ConvertTo-Lot4Port 'monitoring.grafanaPort' $cfg.monitoring.grafanaPort
  blackbox = ConvertTo-Lot4Port 'monitoring.blackboxPort' $cfg.monitoring.blackboxPort
}
$seenPorts = @{}
foreach ($entry in $portValues.GetEnumerator()) {
  if ($seenPorts.ContainsKey($entry.Value)) { throw "Collision de port dans deployment.json: $($entry.Key) et $($seenPorts[$entry.Value])." }
  $seenPorts[$entry.Value] = $entry.Key
}
if ($seenPorts.ContainsKey(1884)) { throw 'Le port 1884 est réservé au binding MQTT local MP2.' }

$subnet = [string]$cfg.network.subnetCidr
$fogSources = @($addresses['fog-a'].ToString(),$addresses['fog-b'].ToString(),$addresses['fog-c'].ToString())
$group = 'Lot4 Managed Firewall'
$plan = switch ($Role) {
  'central' {
    @(
      [pscustomobject]@{Role=$Role;Name='Lot4 Managed - Central MQTT';Direction='Inbound';Action='Allow';Protocol='TCP';LocalPort=$portValues.mqtt;RemoteAddresses=$fogSources;Profile='Private';Group=$group}
      [pscustomobject]@{Role=$Role;Name='Lot4 Managed - Central Scheduler';Direction='Inbound';Action='Allow';Protocol='TCP';LocalPort=$portValues.scheduler;RemoteAddresses=@($subnet);Profile='Private';Group=$group}
    )
  }
  'fog-a' { @([pscustomobject]@{Role=$Role;Name='Lot4 Managed - Fog A API';Direction='Inbound';Action='Allow';Protocol='TCP';LocalPort=$portValues.'fog-a';RemoteAddresses=@($addresses.central.ToString());Profile='Private';Group=$group}) }
  'fog-b' { @([pscustomobject]@{Role=$Role;Name='Lot4 Managed - Fog B API';Direction='Inbound';Action='Allow';Protocol='TCP';LocalPort=$portValues.'fog-b';RemoteAddresses=@($addresses.central.ToString());Profile='Private';Group=$group}) }
  'fog-c' { @([pscustomobject]@{Role=$Role;Name='Lot4 Managed - Fog C API';Direction='Inbound';Action='Allow';Protocol='TCP';LocalPort=$portValues.'fog-c';RemoteAddresses=@($addresses.central.ToString());Profile='Private';Group=$group}) }
}

if (-not $Apply) {
  Write-Host "Simulation pare-feu pour $Role; aucune règle Windows Firewall ne sera modifiée." -ForegroundColor Cyan
  foreach ($rule in $plan) {
    Write-Host ("{0}: TCP/{1}, sources {2}, profil {3}" -f $rule.Name,$rule.LocalPort,($rule.RemoteAddresses -join ', '),$rule.Profile)
  }
  Write-Host 'Monitoring non inclus: Prometheus, Grafana et Blackbox écoutent sur 127.0.0.1.'
  Write-Host 'Utiliser -Apply dans une console administrateur pour modifier les règles.'
  return $plan
}

if (-not $WhatIfPreference) {
  if ($cfg.addressesConfirmed -ne $true) { throw 'Application refusée: définir addressesConfirmed=true après vérification des adresses des quatre PC avant -Apply.' }
  $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
  if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'L’option -Apply requiert une console PowerShell administrateur.' }

  $legacyNames = switch ($Role) {
    'central' { @('Lot4-central-TCP-1883','Lot4-central-TCP-8100','Lot4 MQTT LAN','Lot4 Scheduler API','Lot4 MP4 Dashboard') }
    'fog-a' { @('Lot4-fog-a-TCP-8101','Lot4 Fog A API') }
    'fog-b' { @('Lot4-fog-b-TCP-8102','Lot4 Fog B API') }
    'fog-c' { @('Lot4-fog-c-TCP-8103','Lot4 Fog C API') }
  }
  $legacyFound = @()
  foreach ($legacyName in $legacyNames) {
    $legacyFound += @(Get-NetFirewallRule -DisplayName $legacyName -ErrorAction SilentlyContinue | Where-Object {
      $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' -and $_.Action -eq 'Allow'
    })
  }
  if ($legacyFound.Count) {
    $names = @($legacyFound | Select-Object -ExpandProperty DisplayName -Unique) -join ', '
    throw "Application annulée: règles historiques actives détectées ($names). Aucune règle n’a été supprimée; les examiner et les retirer manuellement avant de relancer."
  }
}

foreach ($rule in $plan) {
  $target = "TCP/$($rule.LocalPort) depuis $($rule.RemoteAddresses -join ', ')"
  if (-not $PSCmdlet.ShouldProcess($target,"Créer ou mettre à jour '$($rule.Name)'")) { continue }
  $existingRules = @(Get-NetFirewallRule -DisplayName $rule.Name -ErrorAction SilentlyContinue)
  if ($existingRules.Count -gt 1) { throw "Plusieurs règles portent le nom géré '$($rule.Name)'; aucune n’a été supprimée." }
  if ($existingRules.Count -eq 1) {
    $existing = $existingRules[0]
    if ($existing.Group -ne $group) { throw "La règle '$($rule.Name)' n’appartient pas au groupe géré Lot4; aucune modification effectuée." }
    Set-NetFirewallRule -InputObject $existing -Enabled True -Direction Inbound -Action Allow -Profile Private -Description 'Gérée par deployment/lot4/core/scripts/Set-Lot4-Firewall.ps1.' -ErrorAction Stop | Out-Null
    $addressFilter = Get-NetFirewallAddressFilter -AssociatedNetFirewallRule $existing -ErrorAction Stop
    Set-NetFirewallAddressFilter -InputObject $addressFilter -RemoteAddress $rule.RemoteAddresses -ErrorAction Stop | Out-Null
    $portFilter = Get-NetFirewallPortFilter -AssociatedNetFirewallRule $existing -ErrorAction Stop
    Set-NetFirewallPortFilter -InputObject $portFilter -Protocol TCP -LocalPort $rule.LocalPort -ErrorAction Stop | Out-Null
  } else {
    New-NetFirewallRule -DisplayName $rule.Name -Group $group -Direction Inbound -Action Allow -Protocol TCP -LocalPort $rule.LocalPort -RemoteAddress $rule.RemoteAddresses -Profile Private -Description 'Gérée par deployment/lot4/core/scripts/Set-Lot4-Firewall.ps1.' -ErrorAction Stop | Out-Null
  }
}
Write-Host "Règles pare-feu appliquées pour $Role." -ForegroundColor Green
return $plan
