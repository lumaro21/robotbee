# Revisa (sin cambiar nada) por qué el EV3 no acepta la llave del PC. Pide la contraseña del EV3.
param([string]$Ip = "192.168.0.108", [string]$Usuario = "robot")
$hosts = Join-Path $PSScriptRoot "..\..\datos\ev3\known_hosts"
Write-Host "Escribe la contraseña del EV3 y presiona Enter (tienes 2 minutos)." -ForegroundColor Cyan
$remoto = "echo '--- permisos ---'; ls -ld ~ ~/.ssh ~/.ssh/authorized_keys; " +
          "echo '--- llaves (inicio de cada linea) ---'; cut -c1-40 ~/.ssh/authorized_keys | cat -A; " +
          "echo '--- configuracion ssh ---'; grep -iE '^(StrictModes|AuthorizedKeysFile|PubkeyAuthentication)' /etc/ssh/sshd_config || echo '(valores de fabrica)'; " +
          "echo '--- usuario ---'; id"
ssh -o "UserKnownHostsFile=$hosts" "$Usuario@$Ip" $remoto
