[CmdletBinding(SupportsShouldProcess=$true)]
param(
  [Parameter(Mandatory=$true)][ValidateSet('central','fog-a','fog-b','fog-c')][string]$Role,
  [string]$ConfigPath = (Join-Path $PSScriptRoot 'config\deployment.json'),
  [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$script = Join-Path (Split-Path $PSScriptRoot -Parent) 'core\deployment\Configure-Firewall.ps1'
if (-not (Test-Path -LiteralPath $script -PathType Leaf)) { throw "Script pare-feu Core introuvable: $script" }
& $script -Role $Role -ConfigPath $ConfigPath -Apply:$Apply -WhatIf:$WhatIfPreference
