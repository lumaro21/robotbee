"""Robot simulado en una habitación virtual, para probar sin hardware.

Usa las mismas convenciones que el robot real (ver base.py). La habitación mide
400 cm hacia adelante por 300 cm de ancho y tiene una mesa justo enfrente del
punto de partida.
"""
from __future__ import annotations

import math
import threading

from robot.cuerpo.base import (
    COLORES_LUZ, EMOCIONES, MAX_AVANCE_CM, MAX_GIRO_GRADOS, Cuerpo, Movimiento, Odometria,
    validar_opcion, validar_rango,
)
from robot.mapa import dibujar


def _caja(x0, y0, x1, y1):
    return [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]


HABITACION = _caja(0, 0, 400, 300) + _caja(200, 120, 260, 180)  # paredes + mesa
INICIO = (50.0, 150.0, 0.0)
ALCANCE_SONAR = 255.0
PASO_CM = 0.5


def _cruz(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _rayo(origen, direccion, pared) -> float | None:
    """Distancia desde origen hasta la pared siguiendo direccion (o None si no la toca)."""
    a, b = pared
    v = (b[0] - a[0], b[1] - a[1])
    w = (a[0] - origen[0], a[1] - origen[1])
    denominador = _cruz(direccion, v)
    if abs(denominador) < 1e-9:
        return None
    t = _cruz(w, v) / denominador
    s = _cruz(w, direccion) / denominador
    return t if t >= 0 and 0 <= s <= 1 else None


def _distancia_a_segmento(p, pared) -> float:
    a, b = pared
    v = (b[0] - a[0], b[1] - a[1])
    largo2 = v[0] ** 2 + v[1] ** 2
    t = 0.0 if largo2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * v[0] + (p[1] - a[1]) * v[1]) / largo2))
    return math.dist(p, (a[0] + t * v[0], a[1] + t * v[1]))


class CuerpoSimulado(Cuerpo):
    tipo = "simulado"
    RADIO_CM = 8.0  # el robot se modela como un círculo

    def __init__(self, paredes=None, inicio=INICIO, distancia_seguridad_cm: float = 15.0,
                 huecos=None, sensor_piso: bool = False, sensores_lados: bool = False) -> None:
        self.paredes = list(HABITACION if paredes is None else paredes)
        # Huecos = zonas sin piso (una escalera hacia abajo): (x0, y0, x1, y1)
        self.huecos = list(huecos or [])
        self.sensor_piso = sensor_piso  # un sensor de color mirando al piso, al frente
        self.sensores_lados = sensores_lados
        self.caido = False  # si alguna vez el robot quedó encima de un hueco
        self.odometria = Odometria(*inicio)
        self.seguridad = distancia_seguridad_cm
        self.emocion = "neutral"
        self.color_luz = "apagada"
        self.sonidos: list[tuple[int, int]] = []
        self._choque = False
        self._parar = threading.Event()

    def _sonar(self, x: float, y: float, rumbo: float) -> float:
        r = math.radians(rumbo)
        u = (math.cos(r), math.sin(r))
        frente = (x + self.RADIO_CM * u[0], y + self.RADIO_CM * u[1])
        distancias = [d for pared in self.paredes if (d := _rayo(frente, u, pared)) is not None]
        return min(distancias + [ALCANCE_SONAR])

    def _sin_piso(self, x: float, y: float) -> bool:
        return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in self.huecos)

    def _ve_borde(self, x: float, y: float, rumbo: float) -> bool:
        """El sensor del piso va al frente, un poco por delante de las ruedas."""
        r = math.radians(rumbo)
        alcance = self.RADIO_CM + 3
        return self.sensor_piso and self._sin_piso(x + alcance * math.cos(r),
                                                   y + alcance * math.sin(r))

    def _choca(self, x: float, y: float) -> bool:
        return any(_distancia_a_segmento((x, y), p) < self.RADIO_CM for p in self.paredes)

    def info(self) -> dict:
        return {
            "cuerpo": "simulado",
            "descripcion": "Habitación virtual de 400 cm (adelante) x 300 cm (ancho) con una "
                           "mesa de 60 x 60 cm. Sensores: ultrasonido al frente, tacto y giroscopio.",
            "bateria_pct": 100,
            "distancia_seguridad_cm": self.seguridad,
            "avisos": [],
            "pose": self.pose(),
        }

    def sensores(self) -> dict:
        o = self.odometria
        datos = {"ultrasonido_cm": round(self._sonar(o.x, o.y, o.rumbo), 1),
                 "tacto_presionado": self._choque,
                 "giroscopio_grados": round(o.rumbo, 1),
                 "bateria_pct": 100}
        if self.sensores_lados:
            datos["izquierda_cm"] = round(self._sonar(o.x, o.y, o.rumbo - 90), 1)
            datos["derecha_cm"] = round(self._sonar(o.x, o.y, o.rumbo + 90), 1)
        if self.sensor_piso:
            borde = self._ve_borde(o.x, o.y, o.rumbo)
            datos["piso_reflejo_pct"] = 0 if borde else 40
            datos["borde_adelante"] = borde
        return datos

    def avanzar(self, cm: float, velocidad: int = 30) -> Movimiento:
        validar_rango(cm, MAX_AVANCE_CM, "cm")
        o = self.odometria
        if cm > 0 and self._ve_borde(o.x, o.y, o.rumbo):
            return Movimiento(False, "hay un borde adelante (no veo piso), no avanzo")
        if cm > 0 and (d := self._sonar(o.x, o.y, o.rumbo)) < self.seguridad:
            return Movimiento(False, f"hay un obstáculo a {d:.0f} cm, no avanzo")
        self._parar.clear()
        self._choque = False
        r = math.radians(o.rumbo)
        u = (math.cos(r), math.sin(r))
        signo = 1 if cm >= 0 else -1
        recorrido, motivo = 0.0, "ok"
        while recorrido < abs(cm) - 1e-9:
            if self._parar.is_set():
                motivo = "detenido por orden"
                break
            x = o.x + signo * recorrido * u[0]
            y = o.y + signo * recorrido * u[1]
            if cm > 0 and self._ve_borde(x, y, o.rumbo):
                motivo = "borde: no hay piso adelante"
                break
            if cm > 0 and (d := self._sonar(x, y, o.rumbo)) < self.seguridad:
                motivo = f"obstáculo a {d:.0f} cm"
                break
            paso = min(PASO_CM, abs(cm) - recorrido)
            if self._choca(x + signo * paso * u[0], y + signo * paso * u[1]):
                self._choque = True
                motivo = "choque: se presionó el sensor de tacto"
                break
            recorrido += paso
            if self._sin_piso(o.x + signo * recorrido * u[0], o.y + signo * recorrido * u[1]):
                self.caido = True  # se fue por la escalera: las pruebas verifican que nunca pase
                motivo = "me caí por un borde"
                break
        avance = signo * recorrido
        o.avanzar(avance)
        return Movimiento(motivo == "ok", motivo, avance_cm=round(avance, 1))

    def girar(self, grados: float, velocidad: int = 30) -> Movimiento:
        validar_rango(grados, MAX_GIRO_GRADOS, "grados")
        self.odometria.girar(grados)
        return Movimiento(True, "ok", giro_grados=round(grados, 1))

    def detener(self) -> None:
        self._parar.set()

    def pitar(self, frecuencia: int = 880, ms: int = 200) -> None:
        self.sonidos.append((frecuencia, ms))

    melodia_sonando: list | None = None

    def melodia(self, notas, repetir: bool = True) -> None:
        self.melodia_sonando = list(notas)

    def parar_melodia(self) -> None:
        self.melodia_sonando = None

    def expresar(self, emocion: str) -> None:
        validar_opcion(emocion, EMOCIONES, "Emoción")
        self.emocion = emocion

    def luz(self, color: str, parpadeo: bool = False) -> None:
        validar_opcion(color, COLORES_LUZ, "Color")
        self.color_luz = color + (" (parpadeando)" if parpadeo and color != "apagada" else "")

    def mapa(self) -> str:
        o = self.odometria
        return dibujar(o.rastro, o.x, o.y, o.rumbo, self.paredes)
