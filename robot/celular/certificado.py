"""Certificado HTTPS propio para la red local.

Safari solo deja usar la cámara en páginas seguras (HTTPS). Como el PC no tiene un
certificado oficial, creamos uno propio; el iPhone mostrará un aviso la primera vez.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import socket
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def ip_local() -> str:
    """IP del PC en la red WiFi. No envía nada: solo pregunta la ruta."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def ips_locales() -> list[str]:
    ips = {ip_local(), "127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ips)


def _ips_del_certificado(ruta: Path) -> set[str]:
    cert = x509.load_pem_x509_certificate(ruta.read_bytes())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}


def asegurar_certificado(carpeta: Path, ip_necesaria: str) -> tuple[Path, Path]:
    """Devuelve (certificado, clave). Lo crea, o lo rehace si la IP del PC cambió."""
    carpeta.mkdir(parents=True, exist_ok=True)
    cert, clave = carpeta / "certificado.pem", carpeta / "clave.pem"
    if cert.exists() and clave.exists():
        try:
            if ip_necesaria in _ips_del_certificado(cert):
                return cert, clave
        except (ValueError, x509.ExtensionNotFound):
            pass

    llave = ec.generate_private_key(ec.SECP256R1())
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Robot - certificado local")])
    ips = sorted(set(ips_locales()) | {ip_necesaria})
    ahora = dt.datetime.now(dt.timezone.utc)
    certificado = (
        x509.CertificateBuilder()
        .subject_name(nombre).issuer_name(nombre)
        .public_key(llave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(ahora - dt.timedelta(days=1))
        .not_valid_after(ahora + dt.timedelta(days=820))  # iOS acepta máximo 825 días
        .add_extension(x509.SubjectAlternativeName(
            [x509.DNSName("localhost")] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]),
            critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(llave, hashes.SHA256())
    )
    cert.write_bytes(certificado.public_bytes(serialization.Encoding.PEM))
    clave.write_bytes(llave.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    return cert, clave
