[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$Path,
  [Parameter(Mandatory=$true)][System.Collections.IDictionary]$ManagedValues,
  [switch]$UpdateExisting
)
$ErrorActionPreference = 'Stop'
if (-not $ManagedValues.Count) { throw 'Aucune variable de configuration fournie.' }

$managedKeys = @{}
foreach ($key in $ManagedValues.Keys) {
  if ([string]$key -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') { throw 'Nom de variable .env invalide.' }
  $managedKeys[[string]$key] = $true
}

$fullPath = [System.IO.Path]::GetFullPath($Path)
$directory = Split-Path -Parent $fullPath
if (-not (Test-Path -LiteralPath $directory -PathType Container)) {
  New-Item -ItemType Directory -Path $directory -Force | Out-Null
}
$exists = Test-Path -LiteralPath $fullPath -PathType Leaf
$existingLines = @()
if ($exists) { $existingLines = [System.IO.File]::ReadAllLines($fullPath) }

$result = New-Object 'System.Collections.Generic.List[string]'
$writtenKeys = @{}
foreach ($line in $existingLines) {
  if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=') {
    $key = $matches[1]
    if ($managedKeys.ContainsKey($key)) {
      if (-not $writtenKeys.ContainsKey($key)) {
        [void]$result.Add("$key=$($ManagedValues[$key])")
        $writtenKeys[$key] = $true
      }
      continue
    }
  }
  [void]$result.Add($line)
}
foreach ($key in $ManagedValues.Keys) {
  if (-not $writtenKeys.ContainsKey([string]$key)) {
    [void]$result.Add("$key=$($ManagedValues[$key])")
  }
}

$content = [string]::Join([Environment]::NewLine,$result.ToArray()) + [Environment]::NewLine
if ($exists) {
  $currentContent = [System.IO.File]::ReadAllText($fullPath)
  if ($currentContent -ceq $content) {
    Write-Host "Configuration déjà à jour: $fullPath" -ForegroundColor Green
    return
  }
  if (-not $UpdateExisting) {
    throw "Le fichier existe déjà et nécessite une mise à jour explicite: $fullPath. Utiliser -UpdateExisting après vérification."
  }
}

$backupPath = $null
if ($exists) {
  $timestamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
  $backupPath = "$fullPath.bak-$timestamp"
  if (Test-Path -LiteralPath $backupPath) { $backupPath = "$backupPath-$([guid]::NewGuid().ToString('N'))" }
}

$temporaryPath = "$fullPath.tmp-$([guid]::NewGuid().ToString('N'))"
try {
  $encoding = [System.Text.UTF8Encoding]::new($false)
  [System.IO.File]::WriteAllText($temporaryPath,$content,$encoding)
  if ($exists) { [System.IO.File]::Replace($temporaryPath,$fullPath,$backupPath) }
  else { [System.IO.File]::Move($temporaryPath,$fullPath) }
} catch {
  if (Test-Path -LiteralPath $temporaryPath) { Remove-Item -LiteralPath $temporaryPath -ErrorAction SilentlyContinue }
  throw
}
if ($exists) { Write-Host "Sauvegarde créée: $backupPath" -ForegroundColor Yellow }
Write-Host "Configuration mise à jour: $fullPath" -ForegroundColor Green
