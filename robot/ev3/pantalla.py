"""Ojos animados para la pantalla del EV3 (178 x 128 píxeles, blanco y negro)."""
from __future__ import annotations

from robot.ev3.protocolo import (
    FILLCIRCLE, FILLWINDOW, LCS, LCX, LINE, SELECT_FONT, TEXT, TOPLINE, UPDATE, opUI_DRAW,
)

NEGRO, BLANCO = 1, 0
OJOS = ((52, 58), (126, 58))  # centros de los ojos


def _circulo(color: int, x: int, y: int, r: int) -> bytes:
    return bytes([opUI_DRAW, FILLCIRCLE]) + LCX(color) + LCX(x) + LCX(y) + LCX(r)


def _linea(x0: int, y0: int, x1: int, y1: int, grosor: int = 3) -> bytes:
    return b"".join(bytes([opUI_DRAW, LINE]) + LCX(NEGRO) + LCX(x0) + LCX(y0 + i)
                    + LCX(x1) + LCX(y1 + i) for i in range(grosor))


def _texto(x: int, y: int, texto: str) -> bytes:
    return (bytes([opUI_DRAW, SELECT_FONT]) + LCX(1)
            + bytes([opUI_DRAW, TEXT]) + LCX(NEGRO) + LCX(x) + LCX(y) + LCS(texto))


def _ojo(emocion: str, x: int, y: int) -> bytes:
    if emocion == "feliz":  # media luna hacia arriba: ^ ^
        return _circulo(NEGRO, x, y, 24) + _circulo(BLANCO, x, y + 14, 26)
    if emocion == "triste":  # ojos caídos
        return _circulo(NEGRO, x, y + 4, 22) + _circulo(BLANCO, x, y - 16, 24)
    if emocion == "sorprendido":
        return _circulo(NEGRO, x, y, 28) + _circulo(BLANCO, x, y, 23) + _circulo(NEGRO, x, y, 9)
    if emocion == "pensando":  # mira hacia arriba a la derecha
        return _circulo(NEGRO, x, y, 24) + _circulo(BLANCO, x + 9, y - 10, 8)
    if emocion == "dormido":
        return _linea(x - 22, y + 4, x + 22, y + 4, grosor=4)
    # neutral / escuchando: ojo con brillo
    return _circulo(NEGRO, x, y, 24) + _circulo(BLANCO, x - 8, y - 9, 6)


def ojos(emocion: str) -> bytes:
    """Operaciones que dibujan la cara para una emoción."""
    ops = bytes([opUI_DRAW, TOPLINE]) + LCX(0)
    ops += bytes([opUI_DRAW, FILLWINDOW]) + LCX(BLANCO) + LCX(0) + LCX(0)
    for x, y in OJOS:
        ops += _ojo(emocion, x, y)
    if emocion == "triste":
        ops += _linea(30, 28, 70, 20) + _linea(108, 20, 148, 28)
    elif emocion == "dormido":
        ops += _texto(140, 12, "z z z")
    elif emocion == "escuchando":
        ops += _texto(50, 108, "te escucho...")
    elif emocion == "pensando":
        ops += _texto(80, 108, ". . .")
    return ops + bytes([opUI_DRAW, UPDATE])
