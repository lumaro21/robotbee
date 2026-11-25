"""Lo que todo cuerpo de robot sabe hacer.

El cerebro (Claude) solo habla con esta interfaz, así que podemos cambiar el EV3
por otro robot sin tocar lo demás.

Convenciones:
- Distancias en cm y ángulos en grados.
- girar(+) = a la derecha, girar(-) = a la izquierda.
- Posición relativa al punto de partida: x = hacia adelante (dirección inicial),
  y = hacia la derecha. rumbo 0 = dirección inicial, 90 = mirando a la derecha.
"""
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass

from robot.mapa import dibujar

EMOCIONES = ("neutral", "feliz", "triste", "sorprendido", "pensando", "dormido", "escuchando",
             "enojado", "confundido", "amor")
COLORES_LUZ = ("apagada", "verde", "roja", "naranja")
MAX_AVANCE_CM = 200
MAX_GIRO_GRADOS = 360


class ErrorRobot(Exception):
    """Error con un mensaje que se le puede mostrar tal cual al usuario."""


@dataclass
class Movimiento:
    completado: bool
    motivo: str = "ok"
    avance_cm: float = 0.0
    giro_grados: float = 0.0

    def como_dict(self) -> dict:
        return asdict(self)


def normalizar_angulo(grados: float) -> float:
    """Lleva un ángulo al rango (-180, 180]."""
    g = (grados + 180.0) % 360.0 - 180.0
    return 180.0 if g == -180.0 else g


def validar_rango(valor: float, maximo: float, unidad: str) -> None:
    if not math.isfinite(valor) or abs(valor) > maximo:
        raise ErrorRobot(f"Máximo {maximo} {unidad} por movimiento (pediste {valor}). "
                         "Divide el movimiento en partes.")


def validar_opcion(valor: str, opciones: tuple[str, ...], que: str) -> None:
    if valor not in opciones:
        raise ErrorRobot(f"{que} desconocido: {valor}. Opciones: {', '.join(opciones)}")


class Odometria:
    """Posición estimada a partir de lo que se ha movido."""

    def __init__(self, x: float = 0.0, y: float = 0.0, rumbo: float = 0.0) -> None:
        self.x, self.y, self.rumbo = x, y, rumbo
        self.rastro: list[tuple[float, float]] = [(x, y)]

    def avanzar(self, cm: float) -> None:
        r = math.radians(self.rumbo)
        self.x += cm * math.cos(r)
        self.y += cm * math.sin(r)
        self.rastro.append((self.x, self.y))

    def girar(self, grados: float) -> None:
        self.rumbo = normalizar_angulo(self.rumbo + grados)

    def como_dict(self) -> dict:
        return {"x_cm": round(self.x, 1), "y_cm": round(self.y, 1),
                "rumbo_grados": round(self.rumbo, 1)}


class Cuerpo(ABC):
    tipo = "?"
    odometria: Odometria
    # True = se mueve sin anunciar cada paso por su bocina (por ejemplo, al explorar solo)
    callado = False

    @abstractmethod
    def info(self) -> dict: ...

    @abstractmethod
    def avanzar(self, cm: float, velocidad: int = 30) -> Movimiento: ...

    @abstractmethod
    def girar(self, grados: float, velocidad: int = 30) -> Movimiento: ...

    @abstractmethod
    def detener(self) -> None: ...

    @abstractmethod
    def sensores(self) -> dict: ...

    @abstractmethod
    def pitar(self, frecuencia: int = 880, ms: int = 200) -> None: ...

    def melodia(self, notas: list[tuple[int, int]], repetir: bool = True) -> None:
        """Toca una melodía [(frecuencia, ms), ...] mientras hace otras cosas (0 = silencio).
        Por defecto no hace nada: cada cuerpo con bocina la implementa."""

    def parar_melodia(self) -> None:
        """Calla la melodía, si hay una sonando."""

    @abstractmethod
    def expresar(self, emocion: str) -> None: ...

    @abstractmethod
    def luz(self, color: str, parpadeo: bool = False) -> None: ...

    def pose(self) -> dict:
        return self.odometria.como_dict()

    def mapa(self) -> str:
        o = self.odometria
        return dibujar(o.rastro, o.x, o.y, o.rumbo)

    def mostrar_actividad(self, texto: str) -> None:
        """Muestra en el cuerpo lo que está haciendo ("Revisando tu agenda"). "" lo quita.
        Solo si el cuerpo tiene pantalla; nunca hace esperar."""

    def encender_pantalla(self, encendida: bool = True) -> None:
        """Enciende o apaga la pantalla del cuerpo, si tiene."""

    def cerrar(self) -> None:
        pass
