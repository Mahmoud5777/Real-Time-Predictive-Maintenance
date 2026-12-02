[CmdletBinding()]
param([string]$ConfigPath = (Join-Path $PSScriptRoot '..\..\automation\config\deployment.json'))

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) { throw "Configuration JSON introuvable: $ConfigPath" }
try { $config = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json -ErrorAction Stop }
catch { throw "Configuration JSON invalide: $ConfigPath" }
if ($config.addressesConfirmed -ne $true) { throw 'Test LAN refusé: confirmer les adresses dans deployment.json avant tout test réseau.' }

$targets = @(
  [pscustomobject]@{Name='MQTT central';Host=[string]$config.centralIp;Port=[int]$config.network.mqttPort;Url=$null},
  [pscustomobject]@{Name='Scheduler';Host=[string]$config.centralIp;Port=[int]$config.schedulerPort;Url="http://$($config.centralIp):$($config.schedulerPort)/health"},
  [pscustomobject]@{Name='Fog A';Host=[string]$config.fogAIp;Port=[int]$config.fogPorts.'fog-a';Url="http://$($config.fogAIp):$($config.fogPorts.'fog-a')/health"},
  [pscustomobject]@{Name='Fog B';Host=[string]$config.fogBIp;Port=[int]$config.fogPorts.'fog-b';Url="http://$($config.fogBIp):$($config.fogPorts.'fog-b')/health"},
  [pscustomobject]@{Name='Fog C';Host=[string]$config.fogCIp;Port=[int]$config.fogPorts.'fog-c';Url="http://$($config.fogCIp):$($config.fogPorts.'fog-c')/health"}
)
$failures = New-Object 'System.Collections.Generic.List[string]'
foreach ($target in $targets) {
  $tcp = Test-NetConnection -ComputerName $target.Host -Port $target.Port -InformationLevel Quiet -WarningAction SilentlyContinue
  if (-not $tcp) {
    Write-Host "TCP FAIL: $($target.Name)"
    $failures.Add("tcp:$($target.Name)")
    continue
  }
  Write-Host "TCP PASS: $($target.Name)"
  if ($target.Url) {
    try {
      $null = Invoke-RestMethod -Uri $target.Url -TimeoutSec 5 -ErrorAction Stop
      Write-Host "HTTP PASS: $($target.Name) /health"
    } catch {
      Write-Host "HTTP FAIL: $($target.Name) /health"
      $failures.Add("health:$($target.Name)")
    }
  }
}
if ($failures.Count) { throw "Vérifications LAN des services échouées: $($failures -join ', ')" }

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path
$manager = Join-Path $PSScriptRoot 'Manage-Lot4-Monitoring.ps1'
& $manager -Action Test -Mode LAN -ConfigPath $ConfigPath -RepositoryRoot $repoRoot
Write-Host 'LOT4 LAN CONNECTIVITY AND MONITORING: PASS' -ForegroundColor Green
