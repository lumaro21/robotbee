"""Reconocer en qué parte de la casa está (cocina, sala...) mientras explora.

De vez en cuando le manda una foto a Claude Haiku, el modelo más barato (una fracción de
centavo por foto), y anota el lugar en la posición donde estaba. Así el mapa del recorrido
queda con nombres, y después se le puede pedir "ve a la cocina".
"""
from __future__ import annotations

import base64

from robot.comandos import normalizar

LUGARES = ("cocina", "sala", "comedor", "habitación", "baño", "pasillo", "oficina",
           "entrada", "balcón", "patio", "garaje", "escalera", "lavandería")
MASCULINOS = {"comedor", "baño", "pasillo", "balcón", "patio", "garaje"}
MODELO = "claude-haiku-5-5"
PREGUNTA = (
    "Esta foto la tomó un robot pequeño que anda por el piso de una casa. ¿En qué parte de "
    "la casa está? Responde solo con una de estas palabras: " + ", ".join(LUGARES)
    + ". Si no se puede saber, responde: no sé.")


def con_articulo(lugar: str) -> str:
    """«la cocina», «el baño»."""
    return ("el " if lugar in MASCULINOS else "la ") + lugar


def a_lugar(lugar: str) -> str:
    """«a la cocina», «al baño»."""
    return "al " + lugar if lugar in MASCULINOS else "a la " + lugar


def interpretar(texto: str) -> str | None:
    """La palabra de LUGARES que aparece en la respuesta, o None."""
    t = normalizar(texto)
    for lugar in LUGARES:
        if normalizar(lugar) in t.split():
            return lugar
    return None


class Etiquetador:
    def __init__(self, cliente, modelo: str = MODELO, gasto=None, registro=print) -> None:
        self.cliente = cliente  # anthropic.Anthropic
        self.modelo = modelo
        self.gasto = gasto  # robot.gasto.Gasto: para que cuente en lo gastado del día
        self.registro = registro

    def lugar(self, jpeg: bytes) -> str | None:
        r = self.cliente.messages.create(
            model=self.modelo,
            max_tokens=1024,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.standard_b64encode(jpeg).decode()}},
                {"type": "text", "text": PREGUNTA},
            ]}],
        )
        if self.gasto is not None:
            from robot.gasto import costo
            self.gasto.sumar(costo(getattr(r, "model", None) or self.modelo,
                                   getattr(r, "usage", None)))
        if r.stop_reason == "refusal":
            return None
        return interpretar(" ".join(b.text for b in r.content if b.type == "text"))
