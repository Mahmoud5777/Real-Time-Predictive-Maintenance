[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][ValidateSet('central','fog-a','fog-b','fog-c')][string]$Role,
  [string]$ConfigPath = (Join-Path $PSScriptRoot 'config\deployment.json')
)

$ErrorActionPreference = 'Stop'
$deployer = Join-Path $PSScriptRoot 'Deploy-FromJson.ps1'
if (-not (Test-Path -LiteralPath $deployer -PathType Leaf)) { throw "Orchestrateur JSON introuvable: $deployer" }
& $deployer -Role $Role -ConfigPath $ConfigPath -GenerateEnv
