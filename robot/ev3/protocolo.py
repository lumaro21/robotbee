"""Codificación de los comandos directos del EV3.

Funciona con el firmware original de LEGO: no hay que instalar nada en el ladrillo.
Formato de un comando (todo en little-endian):

    [largo:2][contador:2][tipo:1][memoria:2][operaciones...]

`largo` no se cuenta a sí mismo. `memoria` reserva las variables globales
(lo que vuelve en la respuesta, 10 bits) y las locales (6 bits).
"""
from __future__ import annotations

import struct

CON_RESPUESTA = 0x00
SIN_RESPUESTA = 0x80
RESPUESTA_OK = 0x02
RESPUESTA_ERROR = 0x04
MAX_GLOBAL = 1019
MAX_LOCAL = 63

# Códigos de operación
opUI_READ = 0x81
opUI_WRITE = 0x82
opUI_DRAW = 0x84
opSOUND = 0x94
opINPUT_DEVICE = 0x99
opOUTPUT_STOP = 0xA3
opOUTPUT_TEST = 0xA9
opOUTPUT_STEP_SYNC = 0xB0
opOUTPUT_CLR_COUNT = 0xB2
opOUTPUT_GET_COUNT = 0xB3
opCOM_GET = 0xD3

# Subcódigos
GET_VBATT = 0x01  # opUI_READ
GET_FW_VERS = 0x0A  # opUI_READ
GET_LBATT = 0x12  # opUI_READ
LED = 0x1B  # opUI_WRITE
TONE = 0x01  # opSOUND
GET_TYPEMODE = 0x05  # opINPUT_DEVICE
READY_SI = 0x1D  # opINPUT_DEVICE
GET_BRICKNAME = 0x0D  # opCOM_GET

# Subcódigos de dibujo (opUI_DRAW)
UPDATE = 0x00
LINE = 0x03
TEXT = 0x05
SELECT_FONT = 0x11
TOPLINE = 0x12
FILLWINDOW = 0x13
FILLCIRCLE = 0x18


def LC0(v: int) -> bytes:
    """Constante corta (-31..31) en un solo byte."""
    if not -31 <= v <= 31:
        raise ValueError(f"LC0 fuera de rango: {v}")
    return bytes([v & 0x3F])


def LC1(v: int) -> bytes:
    if not -127 <= v <= 127:
        raise ValueError(f"LC1 fuera de rango: {v}")
    return b"\x81" + struct.pack("<b", v)


def LC2(v: int) -> bytes:
    if not -32767 <= v <= 32767:
        raise ValueError(f"LC2 fuera de rango: {v}")
    return b"\x82" + struct.pack("<h", v)


def LC4(v: int) -> bytes:
    return b"\x83" + struct.pack("<i", v)


def LCX(v: int) -> bytes:
    """Constante entera con el formato más corto que la represente."""
    v = int(v)
    if -31 <= v <= 31:
        return LC0(v)
    if -127 <= v <= 127:
        return LC1(v)
    if -32767 <= v <= 32767:
        return LC2(v)
    return LC4(v)


def LCS(texto: str) -> bytes:
    """Texto constante terminado en cero."""
    return b"\x84" + texto.encode("latin-1") + b"\x00"


def GVX(i: int) -> bytes:
    """Referencia a la variable global en la posición i (byte)."""
    if i < 32:
        return bytes([0x60 | i])
    if i < 256:
        return b"\xe1" + bytes([i])
    return b"\xe2" + struct.pack("<H", i)


def comando(ops: bytes, contador: int, global_mem: int = 0, local_mem: int = 0,
            respuesta: bool = True) -> bytes:
    if not 0 <= global_mem <= MAX_GLOBAL or not 0 <= local_mem <= MAX_LOCAL:
        raise ValueError("Demasiada memoria pedida para un solo comando")
    tipo = CON_RESPUESTA if respuesta else SIN_RESPUESTA
    resto = struct.pack("<HBH", contador & 0xFFFF, tipo, (local_mem << 10) | global_mem) + ops
    return struct.pack("<H", len(resto)) + resto


def leer_respuesta(datos: bytes) -> tuple[int, int, bytes]:
    """Devuelve (contador, tipo, variables globales) de una respuesta."""
    if len(datos) < 5:
        raise ValueError(f"Respuesta demasiado corta: {datos.hex(' ')}")
    largo = struct.unpack_from("<H", datos, 0)[0]
    contador, tipo = struct.unpack_from("<HB", datos, 2)
    return contador, tipo, bytes(datos[5:2 + largo])
