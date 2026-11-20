"""Encontrar el EV3 en la red cuando cambia de IP (al pasar del WiFi de la casa al hotspot).

Cómo sabe que es NUESTRO EV3 y no otro aparato:
- Si su servidor está corriendo: le pide el saludo HTTPS y solo vale si presenta nuestro
  certificado (solo nuestro EV3 tiene esa clave).
- Si el servidor no corre (para instalarlo): entra por SSH con la llave del PC, que solo
  nuestro EV3 tiene autorizada.

Busca primero en la IP de robot.toml, luego por el nombre ev3dev.local y por último revisa
las redes de este PC (las 254 direcciones de cada una, en paralelo: tarda unos segundos).
"""
from __future__ import annotations

import ipaddress
import socket
import ssl
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from robot.celular.certificado import ips_locales
from robot.ev3_red.cliente import contexto_ev3

NOMBRES = ("ev3dev.local", "ev3dev")
ESPERA_PUERTO_S = 0.6
ESPERA_SALUDO_S = 10  # el saludo TLS en el EV3 es lento
HILOS = 128


def puerto_abierto(ip: str, puerto: int, espera_s: float = ESPERA_PUERTO_S) -> bool:
    try:
        with socket.create_connection((ip, puerto), timeout=espera_s):
            return True
    except OSError:
        return False


def es_nuestro_servidor(ip: str, puerto: int, certificado: Path,
                        espera_s: float = ESPERA_SALUDO_S) -> bool:
    """True si en ip:puerto responde un servidor con el certificado de nuestro EV3."""
    try:
        with socket.create_connection((ip, puerto), timeout=espera_s) as s:
            with contexto_ev3(certificado).wrap_socket(s, server_hostname=None):
                return True
    except (OSError, ssl.SSLError, ValueError):
        return False


def entra_por_ssh(ip: str, usuario: str, opciones_ssh: list[str], espera_s: float = 30) -> bool:
    """True si la llave del PC entra en esa IP (o sea, es nuestro EV3)."""
    try:
        r = subprocess.run(["ssh", *opciones_ssh, f"{usuario}@{ip}", "echo ev3-ok"],
                           capture_output=True, text=True, timeout=espera_s)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and "ev3-ok" in r.stdout


def por_nombre(nombres=NOMBRES) -> list[str]:
    """Las IPs que responden a esos nombres en la red (mDNS), si alguna."""
    encontradas: list[str] = []
    for nombre in nombres:
        try:
            for info in socket.getaddrinfo(nombre, None, socket.AF_INET):
                if info[4][0] not in encontradas:
                    encontradas.append(info[4][0])
        except OSError:
            continue
    return encontradas


def redes_locales(ips=None) -> list[ipaddress.IPv4Network]:
    """Las redes /24 de este PC (sin la de loopback)."""
    redes = []
    for ip in ips if ips is not None else ips_locales():
        try:
            direccion = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if direccion.version != 4 or direccion.is_loopback or direccion.is_link_local:
            continue
        red = ipaddress.ip_network(f"{ip}/24", strict=False)
        if red not in redes:
            redes.append(red)
    return redes


def con_puerto_abierto(redes, puerto: int, excluir=(), probar=puerto_abierto) -> list[str]:
    """Las IPs de esas redes que tienen el puerto abierto (en paralelo)."""
    ips = [str(h) for red in redes for h in red.hosts() if str(h) not in excluir]
    if not ips:
        return []
    with ThreadPoolExecutor(max_workers=HILOS) as hilos:
        abiertos = list(hilos.map(lambda ip: probar(ip, puerto), ips))
    return [ip for ip, abierto in zip(ips, abiertos) if abierto]


def buscar_servidor(ip_actual: str, puerto: int, certificado: Path, registro=print,
                    redes=None, nombres=NOMBRES, verificar=es_nuestro_servidor,
                    probar_puerto=puerto_abierto) -> str | None:
    """La IP donde responde el servidor de nuestro EV3, o None."""
    if ip_actual and verificar(ip_actual, puerto, certificado):
        return ip_actual
    candidatas = [ip for ip in por_nombre(nombres) if ip != ip_actual]
    redes = redes_locales() if redes is None else redes
    if redes:
        registro("Buscando el EV3 en " + ", ".join(str(r) for r in redes) + "...")
        candidatas += [ip for ip in con_puerto_abierto(redes, puerto, {ip_actual},
                                                       probar_puerto)
                       if ip not in candidatas]
    return next((ip for ip in candidatas if verificar(ip, puerto, certificado)), None)


def buscar_por_ssh(ip_actual: str, usuario: str, opciones_ssh: list[str], registro=print,
                   redes=None, nombres=NOMBRES, entrar=entra_por_ssh,
                   probar_puerto=puerto_abierto) -> str | None:
    """La IP donde la llave del PC entra por SSH (el EV3 con su servidor apagado), o None."""
    if ip_actual and probar_puerto(ip_actual, 22) and entrar(ip_actual, usuario, opciones_ssh):
        return ip_actual
    candidatas = [ip for ip in por_nombre(nombres) if ip != ip_actual]
    redes = redes_locales() if redes is None else redes
    if redes:
        registro("Buscando el EV3 por SSH en " + ", ".join(str(r) for r in redes) + "...")
        candidatas += [ip for ip in con_puerto_abierto(redes, 22, {ip_actual}, probar_puerto)
                       if ip not in candidatas]
    return next((ip for ip in candidatas if entrar(ip, usuario, opciones_ssh)), None)
