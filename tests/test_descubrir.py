"""Encontrar el EV3 cuando cambia de IP, y reconectarse solo."""
import datetime as dt
import ipaddress
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from robot.config import Config
from robot.cuerpo.base import ErrorRobot
from robot.cuerpo import ev3_red as modulo_cuerpo
from robot.cuerpo.ev3_red import CuerpoEV3Red
from robot.ev3_red import descubrir, instalar


def certificado_para(carpeta, ip):
    """Un certificado como el del EV3, pero que solo nombra esa IP (no la de la prueba)."""
    carpeta.mkdir(parents=True, exist_ok=True)
    llave = ec.generate_private_key(ec.SECP256R1())
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EV3")])
    ahora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre)
            .public_key(llave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(ahora - dt.timedelta(days=1))
            .not_valid_after(ahora + dt.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address(ip))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
                           critical=False)
            .sign(llave, hashes.SHA256()))
    ruta_cert, ruta_llave = carpeta / "cert.pem", carpeta / "llave.pem"
    ruta_cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    ruta_llave.write_bytes(llave.private_bytes(serialization.Encoding.PEM,
                                               serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
    return ruta_cert, ruta_llave


@pytest.fixture
def servidor_tls(tmp_path):
    """Un servidor TLS en 127.0.0.1 con un certificado hecho para OTRA IP (10.9.9.9)."""
    cert, llave = certificado_para(tmp_path / "ev3", "10.9.9.9")
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(cert, llave)
    escucha = socket.socket()
    escucha.bind(("127.0.0.1", 0))
    escucha.listen()
    puerto = escucha.getsockname()[1]

    def atender():
        while True:
            try:
                conexion, _ = escucha.accept()
            except OSError:
                return
            try:
                with contexto.wrap_socket(conexion, server_side=True):
                    pass
            except (OSError, ssl.SSLError):
                pass

    threading.Thread(target=atender, daemon=True).start()
    yield puerto, cert
    escucha.close()


def test_reconoce_su_certificado_aunque_la_ip_sea_otra(servidor_tls, tmp_path):
    puerto, cert = servidor_tls
    assert descubrir.es_nuestro_servidor("127.0.0.1", puerto, cert, espera_s=5)
    otro, _ = certificado_para(tmp_path / "otro", "127.0.0.1")
    assert not descubrir.es_nuestro_servidor("127.0.0.1", puerto, otro, espera_s=5)


def test_busca_en_la_red_y_solo_acepta_el_suyo():
    redes = [ipaddress.ip_network("10.0.0.0/29")]
    abiertos = {"10.0.0.3", "10.0.0.5"}  # dos aparatos con ese puerto abierto
    nuestro = "10.0.0.5"
    ip = descubrir.buscar_servidor(
        "192.168.0.108", 8444, "cert.pem", registro=lambda *_: None, redes=redes, nombres=(),
        verificar=lambda ip, *_: ip == nuestro, probar_puerto=lambda ip, _: ip in abiertos)
    assert ip == nuestro


def test_si_sigue_en_la_misma_ip_no_busca_nada():
    revisadas = []
    ip = descubrir.buscar_servidor(
        "10.0.0.7", 8444, "cert.pem", registro=lambda *_: None, nombres=(),
        verificar=lambda ip, *_: True,
        probar_puerto=lambda ip, _: revisadas.append(ip) or False)
    assert ip == "10.0.0.7" and revisadas == []


def test_por_ssh_cuando_el_servidor_no_corre():
    redes = [ipaddress.ip_network("10.0.0.0/29")]
    ip = descubrir.buscar_por_ssh(
        "", "robot", [], registro=lambda *_: None, redes=redes, nombres=(),
        entrar=lambda ip, *_: ip == "10.0.0.2", probar_puerto=lambda ip, p: ip in {"10.0.0.2"})
    assert ip == "10.0.0.2"


def test_no_revisa_loopback_ni_redes_repetidas():
    redes = descubrir.redes_locales(["127.0.0.1", "169.254.3.4", "172.20.10.8", "172.20.10.9",
                                     "192.168.56.1"])
    assert [str(r) for r in redes] == ["172.20.10.0/24", "192.168.56.0/24"]


class ClienteFalso:
    """Contesta solo en la IP nueva; en la vieja falla como si el EV3 no estuviera."""
    def __init__(self, ip, *_args, **_kw):
        self.ip = ip

    def pedir(self, metodo, ruta, datos=None, timeout_s=None, reintentar=True):
        if self.ip != "172.20.10.3":
            raise ConnectionError(f"No pude hablar con el EV3 en {self.ip}")
        return {"ultrasonido_cm": 50.0, "motivo": "ok", "grados": {"B": 0, "C": 0}}

    def cerrar(self):
        pass


@pytest.fixture
def cuerpo_que_se_movio(tmp_path, monkeypatch):
    (tmp_path / "certificado.pem").write_text("cert")
    guardadas = []
    monkeypatch.setattr(modulo_cuerpo, "CARPETA", tmp_path)
    monkeypatch.setattr(modulo_cuerpo, "ClienteEV3", ClienteFalso)
    monkeypatch.setattr(modulo_cuerpo, "asegurar_codigo", lambda: "codigo")
    monkeypatch.setattr(descubrir, "buscar_servidor", lambda *a, **k: "172.20.10.3")
    monkeypatch.setattr("robot.config.guardar_valor",
                        lambda seccion, clave, valor: guardadas.append((seccion, clave, valor)))
    cfg = Config()
    cfg.ev3.ip = "192.168.20.232"
    cfg.ev3.pantalla = False
    cuerpo = CuerpoEV3Red(cfg)
    cuerpo.registro = lambda *_: None
    return cuerpo, guardadas


def test_si_cambia_de_ip_se_reconecta_solo(cuerpo_que_se_movio):
    cuerpo, guardadas = cuerpo_que_se_movio
    assert cuerpo.sensores()["ultrasonido_cm"] == 50.0
    assert cuerpo.cfg.ev3.ip == "172.20.10.3"
    assert guardadas == [("ev3", "ip", "172.20.10.3")]


def test_un_movimiento_no_se_repite_solo(cuerpo_que_se_movio):
    cuerpo, _ = cuerpo_que_se_movio
    cuerpo._con_giroscopio = False  # sin giroscopio, lo primero que falla es el movimiento mismo
    with pytest.raises(ErrorRobot, match="Repite la orden"):
        cuerpo.avanzar(10)
    assert cuerpo.avanzar(10).completado  # la segunda vez ya va a la IP nueva


def test_no_busca_a_cada_rato(cuerpo_que_se_movio, monkeypatch):
    cuerpo, _ = cuerpo_que_se_movio
    busquedas = []
    monkeypatch.setattr(descubrir, "buscar_servidor",
                        lambda *a, **k: busquedas.append(1) or None)
    for _ in range(3):  # la primera busca; las siguientes fallan enseguida (EV3 caído)
        with pytest.raises(ErrorRobot, match="No pude hablar|no está respondiendo"):
            cuerpo.sensores()
    assert len(busquedas) == 1


def test_instalar_guarda_la_ip_nueva(monkeypatch):
    guardadas = []
    monkeypatch.setattr(instalar, "guardar_valor",
                        lambda seccion, clave, valor: guardadas.append((seccion, clave, valor)))
    cfg = Config()
    cfg.ev3.ip = "192.168.0.108"
    instalar.usar_ip(cfg, "172.20.10.3", avisar=lambda *_: None)
    assert cfg.ev3.ip == "172.20.10.3" and guardadas == [("ev3", "ip", "172.20.10.3")]
    instalar.usar_ip(cfg, "172.20.10.3", avisar=lambda *_: None)
    assert len(guardadas) == 1  # misma IP: no reescribe nada


def test_ssh_reintenta_si_el_ev3_corta_la_conexion(monkeypatch):
    import subprocess

    respuestas = [
        subprocess.CompletedProcess([], 255, "", "client_loop: send disconnect: Connection reset by peer"),
        subprocess.CompletedProcess([], 255, "", "Connection to 1.2.3.4 port 22 timed out"),
        subprocess.CompletedProcess([], 0, "ok\n", ""),
    ]
    monkeypatch.setattr(instalar.subprocess, "run", lambda *a, **k: respuestas.pop(0))
    monkeypatch.setattr(instalar.time, "sleep", lambda s: None)
    monkeypatch.setattr(instalar, "_opciones_ssh", lambda: [])
    cfg = Config()
    cfg.ev3.ip = "1.2.3.4"
    assert instalar.ssh(cfg, "echo ok") == "ok" and respuestas == []


def test_ssh_no_reintenta_un_error_del_comando(monkeypatch):
    import subprocess

    llamadas = []

    def falla(*a, **k):
        llamadas.append(1)
        return subprocess.CompletedProcess([], 1, "", "chmod: no such file")

    monkeypatch.setattr(instalar.subprocess, "run", falla)
    monkeypatch.setattr(instalar, "_opciones_ssh", lambda: [])
    cfg = Config()
    cfg.ev3.ip = "1.2.3.4"
    with pytest.raises(instalar.ErrorInstalacion, match="no such file"):
        instalar.ssh(cfg, "chmod x")
    assert len(llamadas) == 1
