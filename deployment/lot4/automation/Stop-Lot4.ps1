[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][ValidateSet('central','fog-a','fog-b','fog-c','all-local-sim')][string]$Role,
  [string]$ConfigPath = (Join-Path $PSScriptRoot 'config\deployment.json')
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$core = Join-Path $repoRoot 'deployment\lot4\core'
$generatedDir = Join-Path $PSScriptRoot 'config\generated'
& (Join-Path $PSScriptRoot 'Validate-DeploymentJson.ps1') -ConfigPath $ConfigPath
$cfg = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json -ErrorAction Stop
$projectPrefix = [string]$cfg.deployment.dockerComposeProjectPrefix
$centralProject = "$projectPrefix-physical-central"
if ($centralProject -ne 'lot4-physical-central') { throw 'Le nom du projet Compose doit rester lot4-physical-central.' }
$monitoringManager = Join-Path $core 'scripts\Manage-Lot4-Monitoring.ps1'
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Docker CLI introuvable.' }
if (-not (Test-Path -LiteralPath $monitoringManager -PathType Leaf)) { throw "Gestionnaire monitoring introuvable: $monitoringManager" }

switch ($Role) {
  'central' {
    $generatedCentralEnv = Join-Path $generatedDir '.env.central'
    $centralEnv = if (Test-Path -LiteralPath $generatedCentralEnv -PathType Leaf) { $generatedCentralEnv } else { Join-Path $core 'central\.env' }
    if (-not (Test-Path -LiteralPath $centralEnv -PathType Leaf)) { throw "Configuration Central absente: $centralEnv" }
    & $monitoringManager -Action Stop -Mode LAN -RepositoryRoot $repoRoot
    $centralArgs = @(
      'compose','--project-name',$centralProject,'--env-file',$centralEnv,
      '-f',(Join-Path $repoRoot 'projects\mp2\docker-compose.yml'),
      '-f',(Join-Path $core 'central\docker-compose.lan-central.yml'),
      'stop','scheduler','mosquitto'
    )
    $null = & docker @centralArgs 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Échec de l’arrêt ciblé Central (Scheduler/Mosquitto). Aucun autre projet n’a été arrêté.' }
  }
  { $_ -in 'fog-a','fog-b','fog-c' } {
    $generatedFogEnv = Join-Path $generatedDir ".env.$Role"
    $fogEnv = if (Test-Path -LiteralPath $generatedFogEnv -PathType Leaf) { $generatedFogEnv } else { Join-Path $core 'fog-node\.env.fog' }
    if (-not (Test-Path -LiteralPath $fogEnv -PathType Leaf)) { throw "Configuration Fog absente: $fogEnv" }
    $fogProject = "$projectPrefix-physical-$($Role.Replace('-',''))"
    $fogArgs = @(
      'compose','--project-name',$fogProject,'--env-file',$fogEnv,
      '-f',(Join-Path $core 'fog-node\docker-compose.fog-remote.yml'),
      '--profile',$Role,'stop',$Role
    )
    $null = & docker @fogArgs 2>$null
    if ($LASTEXITCODE -ne 0) { throw "Échec de l’arrêt ciblé du rôle $Role." }
  }
  'all-local-sim' {
    & $monitoringManager -Action Stop -Mode Local -RepositoryRoot $repoRoot
    foreach ($container in @('mp2-scheduler-lan-sim','lot4-sim-mosquitto','mp2-fog-a-lan-sim','mp2-fog-b-lan-sim','mp2-fog-c-lan-sim')) {
      $id = & docker ps -q --filter "name=^${container}$" 2>$null
      if ($LASTEXITCODE -ne 0) { throw "Impossible de vérifier l’état du conteneur $container." }
      if (-not $id) { continue }
      $null = & docker stop $container 2>$null
      if ($LASTEXITCODE -ne 0) { throw "Échec de l’arrêt du conteneur local Lot4 $container." }
    }
  }
}
Write-Host "Arrêt ciblé demandé pour $Role; les volumes et les conteneurs MP4 sont préservés." -ForegroundColor Yellow
