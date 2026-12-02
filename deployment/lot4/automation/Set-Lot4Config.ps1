[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$CentralIP,
    [Parameter(Mandatory=$true)][string]$FogAIP,
    [Parameter(Mandatory=$true)][string]$FogBIP,
    [Parameter(Mandatory=$true)][string]$FogCIP,
    [switch]$UpdateExisting
)
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Bundle = Join-Path $RepoRoot "deployment\lot4\core"
foreach ($ip in @($CentralIP,$FogAIP,$FogBIP,$FogCIP)) {
    $parsed = $null
    if (-not [System.Net.IPAddress]::TryParse($ip,[ref]$parsed) -or $parsed.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
        throw "Invalid IPv4 address: $ip"
    }
}
$centralEnv = Join-Path $Bundle 'central\.env'
$fogEnv = Join-Path $Bundle 'fog-node\.env.fog'
$targets = @($centralEnv,$fogEnv)
$existingFiles = @($targets | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
if ($existingFiles.Count -and -not $UpdateExisting) {
    throw "Un ou plusieurs fichiers .env existent déjà. Vérifier leurs valeurs puis relancer avec -UpdateExisting pour les mettre à jour avec sauvegarde."
}
$writer = Join-Path $PSScriptRoot 'Write-Lot4EnvFile.ps1'
$centralValues = [ordered]@{
    CENTRAL_LAN_IP = $CentralIP
    FOG_A_IP = $FogAIP
    FOG_B_IP = $FogBIP
    FOG_C_IP = $FogCIP
}
$fogValues = [ordered]@{ CENTRAL_LAN_IP = $CentralIP }
& $writer -Path $centralEnv -ManagedValues $centralValues -UpdateExisting:$UpdateExisting
& $writer -Path $fogEnv -ManagedValues $fogValues -UpdateExisting:$UpdateExisting
Write-Host "Lot4 IP configuration generated successfully." -ForegroundColor Green
