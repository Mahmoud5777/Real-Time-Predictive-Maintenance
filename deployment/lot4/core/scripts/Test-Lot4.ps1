[CmdletBinding()]
param(
  [ValidateSet('Local','LAN')][string]$Mode = 'Local',
  [string]$ConfigPath = (Join-Path $PSScriptRoot '..\..\automation\config\deployment.json'),
  [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path,
  [switch]$SkipRuntime
)

$ErrorActionPreference = 'Stop'
if ($SkipRuntime) {
  & (Join-Path $PSScriptRoot 'Validate-Lot4-Config.ps1') -RepositoryRoot $RepositoryRoot
  return
}
$manager = Join-Path $PSScriptRoot 'Manage-Lot4-Monitoring.ps1'
if (-not (Test-Path -LiteralPath $manager -PathType Leaf)) { throw "Gestionnaire monitoring introuvable: $manager" }
& $manager -Action Test -Mode $Mode -ConfigPath $ConfigPath -RepositoryRoot $RepositoryRoot
