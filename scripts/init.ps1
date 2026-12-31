# Creates ./secrets and .env once. Existing values are never overwritten.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$secrets = Join-Path $root "secrets"
New-Item -ItemType Directory -Force $secrets | Out-Null

function New-SecretFile($name, $urlSafeSuffix) {
    $path = Join-Path $secrets $name
    if (Test-Path $path) { return }
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $value = [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_")
    if (-not $urlSafeSuffix) { $value = $value.TrimEnd("=") }
    [IO.File]::WriteAllText($path, $value)
}

New-SecretFile "db_password" $false
New-SecretFile "app_key" $true
if (-not (Test-Path (Join-Path $root ".env"))) { Copy-Item (Join-Path $root ".env.example") (Join-Path $root ".env") }
Write-Output "Gotowe. Sekrety w $secrets (zrob kopie zapasowa pliku app_key)."
