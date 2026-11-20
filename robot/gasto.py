"""Cuánto cuesta cada respuesta de Claude, para que los créditos no se vayan sin darte cuenta.

Solo se gasta cuando Claude piensa una respuesta. Oír (Whisper) y la cámara corren en este
PC y no cuestan nada; una foto solo cuesta cuando Claude decide mirar().
"""
from __future__ import annotations

import json
import threading
from datetime import date
from pathlib import Path

from robot.config import RAIZ

ARCHIVO = RAIZ / "datos" / "gasto.json"

PRECIO_BUSQUEDA = 0.01  # dólares por búsqueda en internet ($10 por cada 1.000)

# Dólares por millón de tokens: (entrada, salida, leer de la caché, escribir en la caché)
PRECIOS = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-opus-5": (5.00, 25.00, 0.50, 6.25),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),  # con preguntas de hasta 100.000 tokens
    "claude-fable-5-2": (8.00, 40.00, 0.20, 10.00),
}


def costo(modelo: str, uso) -> float:
    """Dólares de una llamada, según los tokens que la API dice que usó."""
    entrada, salida, leer, escribir = PRECIOS.get(modelo, PRECIOS["claude-opus-5-5"])

    def n(campo: str) -> int:
        return getattr(uso, campo, 0) or 0

    tokens = (n("input_tokens") * entrada + n("output_tokens") * salida
              + n("cache_read_input_tokens") * leer
              + n("cache_creation_input_tokens") * escribir) / 1_000_000
    return tokens + busquedas(uso) * PRECIO_BUSQUEDA


def busquedas(uso) -> int:
    """Cuántas búsquedas en internet hizo Claude en esa llamada."""
    return getattr(getattr(uso, "server_tool_use", None), "web_search_requests", 0) or 0


class Gasto:
    """Suma lo gastado por día y lo guarda en datos/gasto.json."""

    def __init__(self, archivo: Path = ARCHIVO, hoy=date.today) -> None:
        self.archivo = Path(archivo)
        self._hoy = hoy
        self._candado = threading.Lock()
        self._dias = self._cargar()

    def _cargar(self) -> dict:
        try:
            datos = json.loads(self.archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return datos if isinstance(datos, dict) else {}

    def sumar(self, usd: float) -> dict:
        """Anota una respuesta y devuelve el total de hoy: {"usd": ..., "respuestas": ...}."""
        with self._candado:
            dia = self._dias.setdefault(self._hoy().isoformat(), {"usd": 0.0, "respuestas": 0})
            dia["usd"] = round(dia["usd"] + usd, 6)
            dia["respuestas"] += 1
            try:
                self.archivo.parent.mkdir(parents=True, exist_ok=True)
                self.archivo.write_text(json.dumps(self._dias, indent=1), encoding="utf-8")
            except OSError:
                pass  # si no se puede guardar, igual sigue contando en memoria
            return dict(dia)

    def hoy(self) -> dict:
        with self._candado:
            return dict(self._dias.get(self._hoy().isoformat(), {"usd": 0.0, "respuestas": 0}))
