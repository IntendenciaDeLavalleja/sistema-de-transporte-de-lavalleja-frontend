#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$Backend = (Join-Path $PSScriptRoot '../../sistema-de-transporte-de-lavalleja-backend'),
    [string]$Catalogo
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
$env:STUL_BACKEND = (Resolve-Path -LiteralPath $Backend).Path.Replace('\','/')
if (-not (Test-Path -LiteralPath (Join-Path $env:STUL_BACKEND 'Dockerfile'))) { throw 'Falta el Dockerfile del backend.' }
$openssl = (Get-Command openssl -ErrorAction SilentlyContinue).Source
if (-not $openssl) { $openssl = Join-Path $env:ProgramFiles 'Git/usr/bin/openssl.exe' }
if (-not (Test-Path -LiteralPath $openssl)) { throw 'La prueba requiere OpenSSL en PATH o Git para Windows.' }
if ($Catalogo) { $Catalogo = (Resolve-Path -LiteralPath $Catalogo).Path }
$runId = 'stul-idl-test-' + [Guid]::NewGuid().ToString('N').Substring(0, 10)
$folder = Join-Path ([IO.Path]::GetFullPath([IO.Path]::GetTempPath())) $runId
$compose = @('compose', '-p', $runId, '-f', 'tests/idl/compose.yaml')
$env:TEST_CERTS = $folder.Replace('\','/')
foreach ($key in 'DB_PASS','APP_KEY','CSRF_KEY','MAIL_KEY','GPS_KEY','QA_KEY') {
    [Environment]::SetEnvironmentVariable($key, [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)) + 'a1')
}
$env:STUL_IDL_TEST_PASSWORD = $env:QA_KEY
New-Item -ItemType Directory -Path $folder | Out-Null
try {
    & $openssl req -x509 -nodes -newkey rsa:2048 -days 1 -keyout "$folder/tls.key" -out "$folder/tls.crt" -subj '/CN=mail' -addext 'subjectAltName=DNS:mail,DNS:localhost,IP:127.0.0.1' 2>$null
    if ($LASTEXITCODE) { throw 'No se pudo generar el certificado de prueba.' }
    docker @compose up -d --build --wait --wait-timeout 180 edge
    if ($LASTEXITCODE) { throw 'No se inició el entorno IDL.' }
    docker @compose exec -T api sh -c 'python -m flask check-services --smtp && python -m flask db upgrade -d migrations && python -m flask seed-data && python -m flask create-admin "Prueba IDL" prueba@example.org "$TEST_SECRET" true'
    if ($LASTEXITCODE) { throw 'Falló la configuración del backend de prueba.' }
    if ($Catalogo) {
        docker @compose cp $Catalogo api:/tmp/catalogo.json
        if ($LASTEXITCODE) { throw 'No se pudo copiar el catálogo de prueba.' }
        docker @compose exec -T api python -m flask import-catalog /tmp/catalogo.json
        if ($LASTEXITCODE) { throw 'Falló la importación del catálogo.' }
        $public = Invoke-RestMethod -Uri 'https://localhost:18482/api/lines' -SkipCertificateCheck
        if ($public.lines.Count -ne 0) { throw 'Se publicó un borrador durante la importación.' }
    }
    $env:STUL_BASE_URL = 'https://localhost:18480'
    npm.cmd run test:browser -- tests/deployment.spec.ts tests/street-names.spec.ts tests/viewer.spec.ts --reporter=list
    if ($LASTEXITCODE) { throw 'Falló la prueba de los dos dominios.' }
} finally {
    docker @compose down --volumes --rmi local
    foreach ($file in 'tls.key','tls.crt') {
        $path = Join-Path $folder $file
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
    }
    if ((Get-ChildItem -LiteralPath $folder -Force | Measure-Object).Count -eq 0) {
        Remove-Item -LiteralPath $folder
    }
}
