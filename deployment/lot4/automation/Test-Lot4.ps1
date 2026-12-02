[CmdletBinding()]
param([string]$ConfigPath = (Join-Path $PSScriptRoot 'config\deployment.json'))

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$coreTest = Join-Path $repoRoot 'deployment\lot4\core\scripts\Test-Lot4-LAN.ps1'
if (-not (Test-Path -LiteralPath $coreTest -PathType Leaf)) { throw "Test LAN Core introuvable: $coreTest" }
& $coreTest -ConfigPath $ConfigPath
