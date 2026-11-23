"""El EV3 como cuerpo: ruedas, sensores, sonido, luz y ojos en la pantalla.

Los reflejos (frenar ante un obstáculo o un choque) se revisan unas 30 veces por
segundo mientras el robot se mueve, sin esperar al cerebro.
"""
from __future__ import annotations

import functools
import math
import threading
import time

from robot.config import Config
from robot.cuerpo.base import (
    COLORES_LUZ, EMOCIONES, MAX_AVANCE_CM, MAX_GIRO_GRADOS, Cuerpo, ErrorRobot, Movimiento,
    Odometria, validar_opcion, validar_rango,
)
from robot.ev3.brick import (
    EV3, MASCARA_MOTOR, NOMBRE_TIPO, PUERTOS_ENTRADA, PUERTOS_MOTOR, TIPO_VACIO,
    TODOS_LOS_MOTORES, ErrorEV3,
)
from robot.ev3.pantalla import ojos
from robot.ev3.transporte import abrir_transporte

CLASE_SENSOR = {1: "tacto", 16: "tacto", 5: "ultrasonido", 30: "ultrasonido",
                29: "color", 32: "giroscopio", 33: "infrarrojo"}
MODO_SENSOR = {"tacto": 0, "ultrasonido": 0, "color": 2, "giroscopio": 0, "infrarrojo": 0}
TIPOS_MOTOR = {7, 8}
COLORES = {0: "ninguno", 1: "negro", 2: "azul", 3: "verde", 4: "amarillo", 5: "rojo",
           6: "blanco", 7: "café"}
PATRON_LED = {"apagada": 0, "verde": 1, "roja": 2, "naranja": 3}
GRADOS_POR_SEG_POR_PUNTO = 9  # a velocidad 40, un motor grande gira unos 360°/s


def _con_ev3(metodo):
    """Convierte fallas de conexión en mensajes claros y reconecta la próxima vez."""
    @functools.wraps(metodo)
    def envoltura(self, *args, **kwargs):
        try:
            return metodo(self, *args, **kwargs)
        except OSError as e:
            self._desconectar()
            raise ErrorRobot(str(e) or "Se perdió la conexión con el EV3") from e
        except ErrorEV3 as e:
            raise ErrorRobot(str(e)) from e
    return envoltura


def _limitar(v: float, minimo: int, maximo: int) -> int:
    return int(max(minimo, min(maximo, abs(v))))


class CuerpoEV3(Cuerpo):
    tipo = "ev3"

    def __init__(self, cfg: Config, conectar=None) -> None:
        self.cfg = cfg
        e = cfg.ev3
        self._conectar = conectar or (lambda: EV3(abrir_transporte(e.conexion, e.puerto_bluetooth)))
        self._ev3: EV3 | None = None
        self._tipos: dict[str, int] = {}
        self._sensor: dict[str, int] = {}  # clase -> puerto (0-3)
        self.odometria = Odometria()
        self._parar = threading.Event()
        self._moviendo = threading.Lock()

        izq, der = e.motor_izquierdo.upper(), e.motor_derecho.upper()
        if izq not in PUERTOS_MOTOR or der not in PUERTOS_MOTOR or izq == der:
            raise ValueError("motor_izquierdo y motor_derecho deben ser puertos distintos entre A y D")
        self._izq, self._der = izq, der
        self._motores = MASCARA_MOTOR[izq] | MASCARA_MOTOR[der]
        self._indices = (PUERTOS_MOTOR[izq], PUERTOS_MOTOR[der])
        self._signo = -1 if e.invertir_motores else 1
        # Con giro=+200 el motor del puerto menor va hacia adelante y el otro hacia atrás.
        # Si la izquierda es el puerto menor, +200 gira a la derecha. Se corrige solo si no.
        self._signo_giro = 1 if izq < der else -1

    # --- Conexión -------------------------------------------------------------

    def _brick(self) -> EV3:
        if self._ev3 is None:
            ev3 = self._conectar()
            try:
                tipos = ev3.escanear()
            except Exception:
                ev3.cerrar()
                raise
            self._tipos = tipos
            self._sensor = {}
            for puerto, tipo in tipos.items():
                clase = CLASE_SENSOR.get(tipo)
                if puerto in PUERTOS_ENTRADA and clase and clase not in self._sensor:
                    self._sensor[clase] = PUERTOS_ENTRADA[puerto]
            self._ev3 = ev3
        return self._ev3

    def _desconectar(self) -> None:
        if self._ev3 is not None:
            try:
                self._ev3.cerrar()
            except Exception:
                pass
        self._ev3 = None

    def cerrar(self) -> None:
        self._desconectar()

    # --- Diagnóstico ----------------------------------------------------------

    def _avisos(self) -> list[str]:
        avisos = []
        for lado, puerto in (("izquierda", self._izq), ("derecha", self._der)):
            if self._tipos.get(puerto) not in TIPOS_MOTOR:
                avisos.append(f"La rueda {lado} está configurada en el puerto {puerto}, "
                              "pero ahí no hay motor. Revisa robot.toml o los cables.")
        if not ({"ultrasonido", "infrarrojo"} & set(self._sensor)):
            avisos.append("No hay sensor ultrasónico ni infrarrojo: el robot no puede frenar "
                          "solo ante obstáculos.")
        return avisos

    def _exigir_ruedas(self) -> None:
        faltan = [p for p in (self._izq, self._der) if self._tipos.get(p) not in TIPOS_MOTOR]
        if faltan:
            raise ErrorRobot(f"No hay motor en el puerto {', '.join(faltan)}. "
                             f"Conectado ahora: {self._conectados()}")

    def _conectados(self) -> dict[str, str]:
        return {p: NOMBRE_TIPO.get(t, f"desconocido ({t})")
                for p, t in self._tipos.items() if t not in (0, TIPO_VACIO)}

    @_con_ev3
    def info(self) -> dict:
        ev3 = self._brick()
        volt, pct = ev3.bateria()
        avisos = self._avisos()
        if pct < 15:
            avisos.append(f"Batería baja ({pct}%).")
        return {
            "cuerpo": "ev3",
            "nombre_ladrillo": ev3.nombre(),
            "firmware": ev3.firmware(),
            "bateria_pct": pct,
            "bateria_v": round(volt, 2),
            "conectado": self._conectados(),
            "ruedas": {"izquierda": self._izq, "derecha": self._der,
                       "diametro_cm": self.cfg.ev3.diametro_rueda_cm,
                       "separacion_cm": self.cfg.ev3.distancia_entre_ruedas_cm},
            "distancia_seguridad_cm": self.cfg.distancia_seguridad_cm,
            "avisos": avisos,
            "pose": self.pose(),
        }

    # --- Sensores -------------------------------------------------------------

    def _sensor_obstaculo(self) -> tuple[str, int] | None:
        for clase in ("ultrasonido", "infrarrojo"):
            if clase in self._sensor:
                return clase, self._sensor[clase]
        return None

    @staticmethod
    def _a_cm(clase: str, valor: float | None) -> float | None:
        if valor is None:
            return None
        # El infrarrojo da proximidad en %; 100% son unos 70 cm.
        return valor * 0.7 if clase == "infrarrojo" else valor

    @_con_ev3
    def sensores(self) -> dict:
        ev3 = self._brick()
        clases = list(self._sensor)
        valores = ev3.leer([(self._sensor[c], MODO_SENSOR[c]) for c in clases])
        datos: dict = {}
        for clase, v in zip(clases, valores):
            if clase == "ultrasonido":
                datos["ultrasonido_cm"] = None if v is None else round(v, 1)
            elif clase == "infrarrojo":
                datos["infrarrojo_proximidad_pct"] = None if v is None else round(v)
            elif clase == "tacto":
                datos["tacto_presionado"] = None if v is None else v >= 0.5
            elif clase == "color":
                datos["color"] = None if v is None else COLORES.get(int(v), "desconocido")
            elif clase == "giroscopio":
                datos["giroscopio_grados"] = None if v is None else round(v, 1)
        volt, pct = ev3.bateria()
        datos["bateria_pct"] = pct
        datos["bateria_v"] = round(volt, 2)
        return datos

    # --- Movimiento -----------------------------------------------------------

    def _ejecutar(self, velocidad: int, giro: int, pasos: int, vigilar_obstaculos: bool) -> str:
        """Lanza el movimiento y lo vigila hasta que termina. Devuelve el motivo."""
        ev3 = self._ev3
        seguridad = self.cfg.distancia_seguridad_cm
        vigilar = []  # (clase, puerto, modo)
        obstaculo = self._sensor_obstaculo() if vigilar_obstaculos else None
        if obstaculo:
            vigilar.append((obstaculo[0], obstaculo[1], 0))
        if "tacto" in self._sensor:
            vigilar.append(("tacto", self._sensor["tacto"], 0))

        self._parar.clear()
        ev3.reset_tacho(self._motores)
        ev3.mover_sync(self._motores, velocidad, giro, pasos)
        inicio = time.monotonic()
        limite = inicio + 3 * pasos / max(abs(velocidad) * GRADOS_POR_SEG_POR_PUNTO, 1) + 2
        try:
            while True:
                time.sleep(0.03)
                if self._parar.is_set():
                    ev3.detener(self._motores)
                    return "detenido por orden"
                ocupado, valores = ev3.estado_movimiento(
                    self._motores, [(p, m) for _, p, m in vigilar])
                for (clase, _, _), valor in zip(vigilar, valores):
                    if clase == "tacto":
                        if valor is not None and valor >= 0.5:
                            ev3.detener(self._motores)
                            return "choque: se presionó el sensor de tacto"
                    else:
                        d = self._a_cm(clase, valor)
                        if d is not None and d < seguridad:
                            ev3.detener(self._motores)
                            return f"obstáculo a {d:.0f} cm"
                # Justo después de arrancar el EV3 puede reportar "quieto" por un instante.
                if not ocupado and time.monotonic() - inicio > 0.15:
                    return "ok"
                if time.monotonic() > limite:
                    ev3.detener(self._motores)
                    return "tiempo agotado: ¿las ruedas están atascadas?"
        except BaseException:
            try:
                ev3.detener(self._motores)
            except Exception:
                pass
            raise

    def _grados_rueda(self) -> tuple[float, float]:
        """Grados que avanzó cada rueda (positivo = hacia adelante del robot)."""
        izq, der = self._ev3.tachos(*self._indices)
        return izq * self._signo, der * self._signo

    def _reservar_movimiento(self) -> None:
        if not self._moviendo.acquire(blocking=False):
            raise ErrorRobot("Ya me estoy moviendo. Usa detener() primero.")

    @_con_ev3
    def avanzar(self, cm: float, velocidad: int = 30) -> Movimiento:
        validar_rango(cm, MAX_AVANCE_CM, "cm")
        if abs(cm) < 0.5:
            return Movimiento(True, "nada que hacer")
        ev3 = self._brick()
        self._exigir_ruedas()
        adelante = cm > 0
        obstaculo = self._sensor_obstaculo()
        if adelante and obstaculo:
            d = self._a_cm(obstaculo[0], ev3.leer([(obstaculo[1], 0)])[0])
            if d is not None and d < self.cfg.distancia_seguridad_cm:
                return Movimiento(False, f"hay un obstáculo a {d:.0f} cm, no avanzo")

        diametro = self.cfg.ev3.diametro_rueda_cm
        pasos = round(abs(cm) / (math.pi * diametro) * 360)
        v = _limitar(velocidad, 5, 100) * (1 if adelante else -1) * self._signo
        self._reservar_movimiento()
        try:
            motivo = self._ejecutar(v, 0, pasos, vigilar_obstaculos=adelante)
            izq, der = self._grados_rueda()
        finally:
            self._moviendo.release()
        recorrido = (izq + der) / 2 / 360 * math.pi * diametro
        self.odometria.avanzar(recorrido)
        return Movimiento(motivo == "ok", motivo, avance_cm=round(recorrido, 1))

    @_con_ev3
    def girar(self, grados: float, velocidad: int = 30) -> Movimiento:
        validar_rango(grados, MAX_GIRO_GRADOS, "grados")
        if abs(grados) < 0.5:
            return Movimiento(True, "nada que hacer")
        self._brick()
        self._exigir_ruedas()
        diametro = self.cfg.ev3.diametro_rueda_cm
        separacion = self.cfg.ev3.distancia_entre_ruedas_cm
        pasos = round(abs(grados) * separacion / diametro)
        giro = 200 * self._signo_giro * (1 if grados > 0 else -1)
        v = _limitar(velocidad, 5, 100) * self._signo
        self._reservar_movimiento()
        try:
            motivo = self._ejecutar(v, giro, pasos, vigilar_obstaculos=False)
            izq, der = self._grados_rueda()
        finally:
            self._moviendo.release()
        # Girar a la derecha = rueda izquierda adelante y derecha atrás.
        girado = (izq - der) / 2 * diametro / separacion
        if abs(girado) > 2 and (girado > 0) != (grados > 0):
            self._signo_giro *= -1
            motivo = "giré hacia el lado contrario; ya lo corregí para la próxima vez"
        self.odometria.girar(girado)
        return Movimiento(motivo == "ok", motivo, giro_grados=round(girado, 1))

    def detener(self) -> None:
        self._parar.set()
        if self._ev3 is not None:
            try:
                self._ev3.detener(TODOS_LOS_MOTORES)
            except (OSError, ErrorEV3) as e:
                self._desconectar()
                raise ErrorRobot(f"No pude enviar la orden de parar: {e}") from e

    # --- Expresión ------------------------------------------------------------

    @_con_ev3
    def pitar(self, frecuencia: int = 880, ms: int = 200) -> None:
        self._brick().tono(_limitar(frecuencia, 250, 10000), _limitar(ms, 10, 3000))

    @_con_ev3
    def expresar(self, emocion: str) -> None:
        validar_opcion(emocion, EMOCIONES, "Emoción")
        self._brick().dibujar(ojos(emocion))

    @_con_ev3
    def luz(self, color: str, parpadeo: bool = False) -> None:
        validar_opcion(color, COLORES_LUZ, "Color")
        patron = PATRON_LED[color]
        if parpadeo and patron:
            patron += 3
        self._brick().led(patron)
