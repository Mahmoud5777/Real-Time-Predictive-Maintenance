[CmdletBinding(SupportsShouldProcess=$true)]
param(
  [Parameter(Mandatory=$true)][ValidateSet('central','fog-a','fog-b','fog-c')][string]$Role,
  [string]$ConfigPath = (Join-Path $PSScriptRoot '..\..\automation\config\deployment.json'),
  [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$script = Join-Path (Join-Path (Split-Path $PSScriptRoot -Parent) 'scripts') 'Set-Lot4-Firewall.ps1'
if (-not (Test-Path -LiteralPath $script -PathType Leaf)) { throw "Script pare-feu introuvable: $script" }
& $script -Role $Role -ConfigPath $ConfigPath -Apply:$Apply -WhatIf:$WhatIfPreference
