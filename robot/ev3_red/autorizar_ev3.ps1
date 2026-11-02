# Autoriza la llave del PC en el EV3 (ev3dev). Te pide la contraseña del EV3 UNA sola vez
# (en ev3dev, la de fábrica es: maker). Después el PC entra con la llave, sin contraseña.
param(
    [string]$Ip = "192.168.0.108",
    [string]$Usuario = "robot"
)
$ErrorActionPreference = "Stop"
$datos = Join-Path $PSScriptRoot "..\..\datos\ev3"
# La llave va como texto dentro del comando (no por tubería): PowerShell 5.1 le agrega
# una marca invisible (BOM) a lo que manda por tubería y el EV3 deja de reconocerla.
$llave = (Get-Content -Raw (Join-Path $datos "llave_ssh.pub")).Trim()
$hosts = Join-Path $datos "known_hosts"

Write-Host "Conectando con $Usuario@$Ip ..." -ForegroundColor Cyan
Write-Host "Escribe la contraseña del EV3 (no se ve mientras la escribes) y presiona Enter. Tienes 2 minutos." -ForegroundColor Cyan
$remoto = "mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && " +
          "sed -i 's/^\xEF\xBB\xBF//' ~/.ssh/authorized_keys && " +
          "(grep -qF '$llave' ~/.ssh/authorized_keys || echo '$llave' >> ~/.ssh/authorized_keys) && " +
          "chmod 600 ~/.ssh/authorized_keys && echo LLAVE-INSTALADA"
ssh -o StrictHostKeyChecking=accept-new -o "UserKnownHostsFile=$hosts" "$Usuario@$Ip" $remoto
if ($LASTEXITCODE -eq 0) {
    Write-Host "Listo: el PC ya puede entrar al EV3 con su llave." -ForegroundColor Green
} else {
    Write-Host "No funcionó (código $LASTEXITCODE). Revisa la contraseña o el usuario del EV3." -ForegroundColor Red
}
