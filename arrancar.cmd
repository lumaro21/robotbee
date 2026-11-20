@echo off
rem Doble clic para arrancar RobotBee (pasa los argumentos, por ejemplo -Simulado).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0arrancar.ps1" %*
