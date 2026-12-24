"""Llave SSH, certificado HTTPS y código de acceso para hablar con el EV3 por la red.

Todo queda en datos/ev3 (no lo compartas).
"""
from __future__ import annotations

import secrets
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from robot.celular.certificado import asegurar_certificado
from robot.config import RAIZ

CARPETA = RAIZ / "datos" / "ev3"
LLAVE_SSH = CARPETA / "llave_ssh"
LLAVE_SSH_PUB = CARPETA / "llave_ssh.pub"
HOSTS_CONOCIDOS = CARPETA / "known_hosts"
CODIGO = CARPETA / "codigo.txt"


def asegurar_llave_ssh() -> Path:
    """Crea (una vez) la llave con la que el PC entra al EV3 sin contraseña."""
    CARPETA.mkdir(parents=True, exist_ok=True)
    if not LLAVE_SSH.exists():
        llave = ed25519.Ed25519PrivateKey.generate()
        LLAVE_SSH.write_bytes(llave.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
            serialization.NoEncryption()))
        LLAVE_SSH.chmod(0o600)  # en Mac y Linux, ssh no usa una llave que otros puedan leer
        LLAVE_SSH_PUB.write_bytes(llave.public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH) + b" robot-pc\n")
    return LLAVE_SSH


def asegurar_codigo() -> str:
    """Código secreto que el PC manda en cada pedido al servidor del EV3."""
    CARPETA.mkdir(parents=True, exist_ok=True)
    if CODIGO.exists() and (codigo := CODIGO.read_text(encoding="utf-8").strip()):
        return codigo
    codigo = secrets.token_urlsafe(24)
    CODIGO.write_text(codigo, encoding="utf-8")
    return codigo


def asegurar_certificado_ev3(ip: str = "127.0.0.1") -> tuple[Path, Path]:
    """Certificado HTTPS para el EV3. El PC solo confía en este certificado.

    Se crea una sola vez y no se rehace si cambia la IP: el PC lo reconoce por su clave,
    no por la dirección (ver cliente.contexto_ev3)."""
    cert, clave = CARPETA / "certificado.pem", CARPETA / "clave.pem"
    if cert.exists() and clave.exists():
        return cert, clave
    return asegurar_certificado(CARPETA, ip)
