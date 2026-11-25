"""Melodías para la bocina del EV3 (que toca una nota a la vez): [(frecuencia, ms), ...].

0 = silencio. Se escriben como notas MIDI (60 = do central) y se pasan a frecuencias.
"""
from __future__ import annotations

BPM_BAILE = 126
OCTAVO_MS = round(60_000 / BPM_BAILE / 2)  # una corchea

# Melodía animada en Do - Sol - La menor - Fa, en corcheas. Donde la melodía calla, suena la
# nota del bajo una octava arriba, para que el ritmo no pare (el EV3 no toca dos a la vez).
_MELODIA = [
    76, None, 79, None, 76, 74, 72, None,
    74, None, 79, None, 74, 71, 67, None,
    72, None, 76, None, 72, 69, 64, None,
    72, 74, 76, 77, 76, 74, 72, None,
    79, 79, 76, None, 79, 81, 79, 76,
    74, 74, 71, None, 74, 76, 74, 71,
    72, 72, 69, None, 72, 74, 76, 72,
    77, 76, 74, 72, 74, None, 72, None,
]
_BAJOS = [60, 55, 57, 53]  # do, sol, la, fa (una octava arriba del bajo, para la bocina)


def frecuencia(midi: int) -> int:
    return round(440 * 2 ** ((midi - 69) / 12))


def _baile() -> list[tuple[int, int]]:
    notas = []
    for paso, nota in enumerate(_MELODIA):
        if nota is None:
            nota = _BAJOS[(paso // 8) % 4]
        notas.append((frecuencia(nota), OCTAVO_MS))
    return notas


BAILE = _baile()
