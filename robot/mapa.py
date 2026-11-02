"""Dibuja en texto el recorrido del robot (y las paredes, si se conocen).

Arriba = dirección en la que miraba el robot al empezar. Cada celda ocupa dos
caracteres de ancho para que el dibujo no salga aplastado.
"""
from __future__ import annotations

import math

FLECHAS = ("^", ">", "v", "<")  # rumbo 0, 90, 180, 270


def _muestrear(a, b, paso):
    n = max(1, int(math.dist(a, b) / paso))
    for i in range(n + 1):
        t = i / n
        yield a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def dibujar(rastro, x, y, rumbo, paredes=(), max_filas=24, max_columnas=30) -> str:
    puntos = list(rastro) + [(x, y)] + [p for pared in paredes for p in pared]
    xmin = min(p[0] for p in puntos) - 10
    xmax = max(p[0] for p in puntos) + 10
    ymin = min(p[1] for p in puntos) - 10
    ymax = max(p[1] for p in puntos) + 10
    celda = max(5, math.ceil(max((xmax - xmin) / max_filas, (ymax - ymin) / max_columnas)))
    filas = int((xmax - xmin) / celda) + 1
    columnas = int((ymax - ymin) / celda) + 1
    grilla = [["  "] * columnas for _ in range(filas)]

    def marcar(px, py, simbolo):
        f, c = int((xmax - px) / celda), int((py - ymin) / celda)
        if 0 <= f < filas and 0 <= c < columnas:
            grilla[f][c] = simbolo

    for a, b in paredes:
        for p in _muestrear(a, b, celda / 2):
            marcar(*p, "##")
    for a, b in zip(rastro, rastro[1:]):
        for p in _muestrear(a, b, celda / 2):
            marcar(*p, "· ")
    if rastro:
        marcar(*rastro[0], "S ")
    marcar(x, y, FLECHAS[round(rumbo / 90) % 4] + " ")

    lineas = ["".join(fila).rstrip() for fila in grilla]
    leyenda = (f"Cada celda = {celda} cm. Arriba = hacia donde miraba al empezar. "
               "S = inicio, · = recorrido, ^>v< = robot ahora" + (", ## = pared" if paredes else ""))
    return "\n".join(lineas) + "\n" + leyenda
