#!/bin/sh
# Arranca (o reinicia) el servidor del cuerpo en el EV3. Se copia al EV3 junto al servidor.
cd "$(dirname "$0")" || exit 1
if systemctl is-enabled cuerpo-robot.service >/dev/null 2>&1; then
    # Ya arranca solo con el EV3: basta con cerrarlo y el servicio lo vuelve a abrir
    # (en 2 s) con el código nuevo.
    pkill -f 'python3 servidor_ev3.py' 2>/dev/null
    echo "servidor reiniciando (servicio cuerpo-robot)"
    exit 0
fi
pkill -f 'python3 servidor_ev3.py' 2>/dev/null
sleep 1
setsid nohup python3 servidor_ev3.py > servidor.log 2>&1 < /dev/null &
echo "servidor arrancando"
