import struct

import pytest

from robot.ev3.brick import EV3, ErrorEV3
from robot.ev3.protocolo import GVX, LC1, LC2, LCX, comando, leer_respuesta


def test_tono_igual_al_ejemplo_de_la_documentacion():
    # Ejemplo publicado: tono de 1000 Hz, 1 s, volumen 2, sin respuesta, contador 42.
    ops = bytes([0x94, 0x01]) + LC1(2) + LC2(1000) + LC2(1000)
    assert comando(ops, 42, respuesta=False).hex(" ").upper() == \
        "0F 00 2A 00 80 00 00 94 01 81 02 82 E8 03 82 E8 03"


@pytest.mark.parametrize("valor, esperado", [
    (0, "00"), (31, "1f"), (-1, "3f"), (-31, "21"),
    (32, "81 20"), (-100, "81 9c"), (1000, "82 e8 03"), (100000, "83 a0 86 01 00"),
])
def test_lcx_usa_el_formato_mas_corto(valor, esperado):
    assert LCX(valor).hex(" ") == esperado


def test_gvx():
    assert GVX(0) == b"\x60" and GVX(4) == b"\x64" and GVX(40) == b"\xe1\x28"


def test_memoria_en_la_cabecera():
    # 5 bytes globales y 2 locales -> (2 << 10) | 5 = 0x0805
    assert comando(b"", 1, global_mem=5, local_mem=2)[5:7] == b"\x05\x08"


def test_leer_respuesta():
    assert leer_respuesta(bytes.fromhex("06 00 07 00 02 aa bb cc")) == (7, 2, b"\xaa\xbb\xcc")


class TransporteFalso:
    """Responde con las cargas dadas, copiando el contador del último comando."""

    def __init__(self, cargas, tipo=0x02, desfase=0):
        self.cargas, self.tipo, self.desfase = list(cargas), tipo, desfase
        self.enviados = []

    def enviar(self, datos):
        self.enviados.append(datos)

    def recibir(self, timeout_s):
        contador = struct.unpack_from("<H", self.enviados[-1], 2)[0] - self.desfase
        self.desfase = 0  # solo la primera respuesta llega desfasada
        resto = struct.pack("<HB", contador, self.tipo) + self.cargas.pop(0)
        return struct.pack("<H", len(resto)) + resto

    def cerrar(self):
        pass


def test_bateria():
    t = TransporteFalso([struct.pack("<f", 7.9) + bytes([83])])
    volt, pct = EV3(t).bateria()
    assert round(volt, 2) == 7.9 and pct == 83


def test_ignora_respuestas_viejas():
    t = TransporteFalso([b"vieja", b"EV3\x00" + bytes(28)], desfase=1)
    assert EV3(t).nombre() == "EV3"


def test_respuesta_con_error():
    with pytest.raises(ErrorEV3):
        EV3(TransporteFalso([b""], tipo=0x04)).tono(440, 100)


def test_escanear():
    tipos = [30, 0, 16, 0, 126, 0, 126, 0, 126, 0, 7, 0, 7, 0, 8, 0]
    puertos = EV3(TransporteFalso([bytes(tipos)])).escanear()
    assert puertos == {"1": 30, "2": 16, "3": 126, "4": 126, "A": 126, "B": 7, "C": 7, "D": 8}
