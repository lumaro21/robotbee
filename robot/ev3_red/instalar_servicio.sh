#!/bin/sh
# Hace que el cuerpo de RobotBee arranque solo al encender el EV3.
# Se corre UNA vez, con sudo (pide la contraseña del EV3):
#     sudo sh ~/cuerpo_robot/instalar_servicio.sh
# No toca otros servicios (por ejemplo ev3-api, el de main.py en el puerto 8080).
set -e
cp /home/robot/cuerpo_robot/cuerpo-robot.service /etc/systemd/system/cuerpo-robot.service
systemctl daemon-reload
systemctl enable cuerpo-robot.service
# Cierra el que se arrancó a mano y deja que el servicio lo abra.
pkill -f 'python3 servidor_ev3.py' || true
sleep 1
systemctl restart cuerpo-robot.service
echo "Listo: el cuerpo de RobotBee arranca solo al encender el EV3 (servicio cuerpo-robot)."
