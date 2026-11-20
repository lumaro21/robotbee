# Arranca RobotBee con un solo comando: busca el EV3 en la red (aunque haya cambiado de IP),
# instala su servidor si no responde y abre el robot. Si no encuentra el EV3, usa el simulado.
#
#   .\arrancar.ps1             con el EV3
#   .\arrancar.ps1 -Simulado   sin el EV3 (cuerpo virtual)
#
# Si PowerShell no deja correr scripts, usa arrancar.cmd (doble clic) o:
#   powershell -ExecutionPolicy Bypass -File .\arrancar.ps1
param([switch]$Simulado)

Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "No encuentro $python. Instala primero (ver README: 'Para instalar desde cero')." -ForegroundColor Red
    exit 1
}

if ($Simulado) {
    & $python -m robot --cuerpo simulado
    exit $LASTEXITCODE
}

Write-Host "Buscando el EV3..." -ForegroundColor Cyan
& $python -m robot.ev3_red preparar
if ($LASTEXITCODE -eq 0) {
    & $python -m robot
} else {
    Write-Host ""
    Write-Host "No encontré el EV3: arranco con el cuerpo simulado. Para usar el EV3, enciéndelo," -ForegroundColor Yellow
    Write-Host "espera unos 2 minutos a que se conecte a la misma red y vuelve a correr arrancar." -ForegroundColor Yellow
    Write-Host ""
    & $python -m robot --cuerpo simulado
}
exit $LASTEXITCODE
