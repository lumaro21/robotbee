"""Instala el servidor HTTPS en el EV3 por SSH y lo deja arrancando solo al encenderlo.

    python -m robot.ev3_red instalar   # copia todo, reinicia el servidor y lo prueba
    python -m robot.ev3_red arranque   # una sola vez: que arranque solo al encender el EV3
                                       # (pide la contraseña del EV3 para sudo)
    python -m robot.ev3_red estado     # ¿responde? ¿qué tiene conectado?
    python -m robot.ev3_red registro   # últimas líneas del registro del servidor en el EV3
    python -m robot.ev3_red buscar     # encuentra el EV3 en la red y guarda su IP
    python -m robot.ev3_red preparar   # lo busca y, si su servidor no responde, lo instala

Si el EV3 cambió de IP (otra red), instalar y preparar lo buscan solos y guardan la IP
nueva en robot.toml: ya no hace falta cambiarla a mano.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from robot.config import Config, guardar_valor
from robot.ev3_red import descubrir
from robot.ev3_red.cliente import ClienteEV3
from robot.ev3_red.llaves import (
    CARPETA, HOSTS_CONOCIDOS, asegurar_certificado_ev3, asegurar_codigo, asegurar_llave_ssh,
)

SERVIDOR = Path(__file__).with_name("servidor_ev3.py")
ARRANCAR = Path(__file__).with_name("arrancar.sh")
SERVICIO = Path(__file__).with_name("cuerpo-robot.service")
INSTALAR_SERVICIO = Path(__file__).with_name("instalar_servicio.sh")
PANTALLA = Path(__file__).with_name("pantalla_ev3.py")
CARPETA_REMOTA = "cuerpo_robot"
# Todo el reinicio vive en arrancar.sh: así el comando SSH no contiene el nombre del
# servidor y pkill no mata la propia sesión que lo está reiniciando.
REINICIAR = f"sh ~/{CARPETA_REMOTA}/arrancar.sh"
ARRANQUE = f"@reboot sh ~/{CARPETA_REMOTA}/arrancar.sh"


class ErrorInstalacion(Exception):
    pass


def _opciones_ssh() -> list[str]:
    # ServerAlive: si el EV3 se apaga a mitad de camino, SSH se rinde en ~1 minuto en vez de
    # colgarse. No menos: recién encendido, el EV3 tarda >15 s en contestar y se cortaba solo.
    # ConnectTimeout generoso: con el EV3 ocupado, entrar tarda hasta ~20 s.
    return ["-i", str(asegurar_llave_ssh()), "-o", "BatchMode=yes", "-o", "ConnectTimeout=60",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
            "-o", f"UserKnownHostsFile={HOSTS_CONOCIDOS}", "-o", "StrictHostKeyChecking=accept-new"]


CORTES = ("timed out", "reset by peer", "connection closed", "broken pipe", "banner exchange")
INTENTOS = 3  # el EV3 recién encendido corta conexiones a veces: se reintenta (todo es repetible)


def _correr(orden: list[str], timeout_s: float):
    """Corre ssh o scp; si la conexión se corta (no un error del comando), reintenta."""
    for intento in range(1, INTENTOS + 1):
        try:
            r = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout_s)
        except subprocess.TimeoutExpired:
            if intento == INTENTOS:
                raise ErrorInstalacion(f"El EV3 no respondió en {timeout_s:.0f} s.")
            continue
        cortada = r.returncode == 255 and any(c in r.stderr.lower() for c in CORTES)
        if r.returncode == 0 or not cortada or intento == INTENTOS:
            return r
        time.sleep(3)
    return r


def ssh(cfg: Config, comando: str, timeout_s: float = 150) -> str:
    destino = f"{cfg.ev3.usuario_ssh}@{cfg.ev3.ip}"
    r = _correr(["ssh", *_opciones_ssh(), destino, comando], timeout_s)
    if r.returncode != 0:
        raise ErrorInstalacion(f"Falló en el EV3: {comando}\n{r.stderr.strip()}")
    return r.stdout.strip()


def scp(cfg: Config, archivos: list[Path], carpeta_remota: str) -> None:
    destino = f"{cfg.ev3.usuario_ssh}@{cfg.ev3.ip}:{carpeta_remota}/"
    r = _correr(["scp", *_opciones_ssh(), *map(str, archivos), destino], 240)
    if r.returncode != 0:
        raise ErrorInstalacion(f"No pude copiar archivos al EV3:\n{r.stderr.strip()}")


def cliente(cfg: Config) -> ClienteEV3:
    return ClienteEV3(cfg.ev3.ip, cfg.ev3.puerto_red, CARPETA / "certificado.pem",
                      asegurar_codigo(), timeout_s=10)


def esperar_servidor(cfg: Config, segundos: float = 45) -> dict:
    """El EV3 es lento: Python tarda varios segundos en arrancar."""
    c = cliente(cfg)
    limite = time.monotonic() + segundos
    ultimo_error = None
    while time.monotonic() < limite:
        try:
            return c.pedir("GET", "/estado")
        except Exception as e:  # todavía arrancando
            ultimo_error = e
            time.sleep(1.5)
    raise ErrorInstalacion(f"El servidor no respondió en {segundos:.0f} s: {ultimo_error}")


def usar_ip(cfg: Config, ip: str, avisar=print) -> None:
    """Si el EV3 apareció en otra IP, la usa y la guarda en robot.toml."""
    if ip == cfg.ev3.ip:
        return
    avisar(f"El EV3 está ahora en {ip} (antes {cfg.ev3.ip or 'sin IP'}): lo guardo en robot.toml.")
    cfg.ev3.ip = ip
    try:
        guardar_valor("ev3", "ip", ip)
    except OSError as e:
        avisar(f"   No pude guardarla en robot.toml ({e}); cámbiala a mano.")


def buscar(cfg: Config, avisar=print, por_ssh: bool = True) -> str | None:
    """Encuentra el EV3: primero su servidor HTTPS y, si no corre, por SSH. Guarda la IP."""
    certificado = CARPETA / "certificado.pem"
    ip = None
    if certificado.exists():
        ip = descubrir.buscar_servidor(cfg.ev3.ip, cfg.ev3.puerto_red, certificado, avisar)
    if ip is None and por_ssh:
        ip = descubrir.buscar_por_ssh(cfg.ev3.ip, cfg.ev3.usuario_ssh, _opciones_ssh(), avisar)
    if ip is not None:
        usar_ip(cfg, ip, avisar)
    return ip


def instalar(cfg: Config, avisar=print) -> dict:
    if not cfg.ev3.ip or not descubrir.puerto_abierto(cfg.ev3.ip, 22, espera_s=3):
        avisar(f"No encuentro el EV3 en {cfg.ev3.ip or '(sin IP)'}: lo busco en la red...")
        # Sin la IP vieja: ya sabemos que ahí no contesta
        ip = descubrir.buscar_por_ssh("", cfg.ev3.usuario_ssh, _opciones_ssh(), avisar)
        if ip is None:
            raise ErrorInstalacion(
                "No encontré el EV3 en la red. ¿Está encendido y conectado a la misma WiFi "
                "o hotspot que este PC? Recién encendido tarda unos 2 minutos en conectarse.")
        usar_ip(cfg, ip, avisar)
    avisar(f"1. Entrando al EV3 ({cfg.ev3.usuario_ssh}@{cfg.ev3.ip}) con la llave...")
    try:
        sistema = ssh(cfg, "python3 --version; uname -r; command -v crontab || true")
    except ErrorInstalacion as e:
        raise ErrorInstalacion(
            "No pude entrar con la llave. Corre primero robot\\ev3_red\\autorizar_ev3.ps1 "
            f"(te pide la contraseña del EV3 una vez).\n{e}") from e
    avisar("   " + " | ".join(sistema.splitlines()))
    avisar("2. Preparando certificado HTTPS y código de acceso...")
    certificado, clave = asegurar_certificado_ev3(cfg.ev3.ip)  # el mismo de siempre
    codigo = CARPETA / "codigo.txt"
    asegurar_codigo()
    avisar("3. Copiando el servidor al EV3...")
    ssh(cfg, f"mkdir -p ~/{CARPETA_REMOTA}")
    scp(cfg, [SERVIDOR, PANTALLA, ARRANCAR, SERVICIO, INSTALAR_SERVICIO, certificado, clave,
              codigo], CARPETA_REMOTA)
    # arrancar.sh ejecutable: también se puede lanzar desde el menú del EV3 (File Browser).
    ssh(cfg, f"chmod 600 ~/{CARPETA_REMOTA}/clave.pem ~/{CARPETA_REMOTA}/codigo.txt && "
             f"chmod +x ~/{CARPETA_REMOTA}/arrancar.sh")
    avisar("4. Arranque automático al encender el EV3...")
    if arranca_solo(cfg):
        avisar("   activado (servicio cuerpo-robot)")
    elif "crontab" in sistema:
        ssh(cfg, f"(crontab -l 2>/dev/null | grep -v 'arrancar[.]sh'; echo '{ARRANQUE}') "
                 "| crontab -")
    else:
        avisar("   todavía no: actívalo una vez con 'python -m robot.ev3_red arranque' "
               "(pide la contraseña del EV3)")
    avisar("5. Reiniciando el servidor en el EV3 (tarda unos segundos)...")
    ssh(cfg, REINICIAR)
    estado = esperar_servidor(cfg)
    avisar(f"Listo: el EV3 responde por HTTPS. Conectado: {estado.get('puertos')} | "
           f"batería {estado.get('bateria_v')} V")
    return estado


def arranca_solo(cfg: Config) -> bool:
    """¿Está activado el servicio que lo arranca al encender el EV3?"""
    return ssh(cfg, "systemctl is-enabled cuerpo-robot.service 2>/dev/null || true").strip() \
        == "enabled"


def activar_arranque(cfg: Config) -> int:
    """Instala el servicio con sudo. La contraseña la escribe la persona en esta terminal."""
    print("Activando el arranque automático en el EV3. Escribe la contraseña del EV3 cuando "
          "la pida (no se ve mientras la escribes).")
    destino = f"{cfg.ev3.usuario_ssh}@{cfg.ev3.ip}"
    r = subprocess.run(["ssh", "-t", *_opciones_ssh(), destino,
                        f"sudo sh ~/{CARPETA_REMOTA}/instalar_servicio.sh"])
    return r.returncode


def version_local() -> str:
    """La versión de servidor_ev3.py que hay en este PC (la que se instalaría)."""
    import re
    m = re.search(r'^VERSION = "([^"]+)"', SERVIDOR.read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "?"


def preparar(cfg: Config, avisar=print) -> int:
    """Para arrancar.ps1: deja el EV3 listo. 0 = listo, 3 = no está en la red."""
    certificado = CARPETA / "certificado.pem"
    ip = None
    if certificado.exists():
        ip = descubrir.buscar_servidor(cfg.ev3.ip, cfg.ev3.puerto_red, certificado, avisar)
    if ip is not None:
        usar_ip(cfg, ip, avisar)
        try:
            version = cliente(cfg).pedir("GET", "/estado").get("version")
        except Exception:
            version = None
        if version == version_local():
            avisar(f"EV3 listo en {ip}.")
            return 0
        avisar(f"El EV3 tiene una versión vieja del servidor ({version}, la nueva es "
               f"{version_local()}): lo actualizo.")
    else:
        avisar("El servidor del EV3 no responde: intento instalarlo.")
    try:
        instalar(cfg, avisar)
    except ErrorInstalacion as e:
        avisar(f"Error: {e}")
        return 3
    return 0


def main(argv=None) -> int:
    from robot.config import cargar_config
    orden = (argv or sys.argv[1:] or ["instalar"])[0]
    cfg = cargar_config()
    try:
        if orden == "instalar":
            instalar(cfg)
        elif orden == "arranque":
            return activar_arranque(cfg)
        elif orden == "estado":
            print(esperar_servidor(cfg, segundos=5))
        elif orden == "registro":
            print(ssh(cfg, f"tail -n 30 ~/{CARPETA_REMOTA}/servidor.log"))
        elif orden == "buscar":
            ip = buscar(cfg)
            if ip is None:
                print("No encontré el EV3 en la red. ¿Está encendido y en la misma WiFi?")
                return 1
            print(f"El EV3 está en {ip}.")
        elif orden == "preparar":
            return preparar(cfg)
        else:
            print(__doc__)
            return 2
    except ErrorInstalacion as e:
        print(f"Error: {e}")
        return 1
    return 0
