"""Operaciones del ladrillo EV3 (motores, sensores, sonido, luz, pantalla)."""
from __future__ import annotations

import math
import struct
import threading
import time

from robot.ev3.protocolo import (
    FILLWINDOW, GET_BRICKNAME, GET_FW_VERS, GET_LBATT, GET_TYPEMODE, GET_VBATT, GVX, LCX,
    LED, READY_SI, RESPUESTA_ERROR, TONE, comando, leer_respuesta, opCOM_GET,
    opINPUT_DEVICE, opOUTPUT_CLR_COUNT, opOUTPUT_GET_COUNT, opOUTPUT_STEP_SYNC,
    opOUTPUT_STOP, opOUTPUT_TEST, opSOUND, opUI_DRAW, opUI_READ, opUI_WRITE,
)

# Puertos de sensores (1-4) y de motores (A-D)
PUERTOS_ENTRADA = {"1": 0, "2": 1, "3": 2, "4": 3}
PUERTOS_MOTOR = {"A": 0, "B": 1, "C": 2, "D": 3}
MASCARA_MOTOR = {"A": 1, "B": 2, "C": 4, "D": 8}
TODOS_LOS_MOTORES = 0x0F
# Al leer un motor como si fuera un sensor, sus puertos son 16-19
_ENTRADA_DE_MOTOR = {"A": 16, "B": 17, "C": 18, "D": 19}

TIPO_VACIO = 126
NOMBRE_TIPO = {
    1: "tacto (NXT)", 2: "luz (NXT)", 3: "sonido (NXT)", 4: "color (NXT)",
    5: "ultrasonido (NXT)", 6: "temperatura (NXT)", 7: "motor grande", 8: "motor mediano",
    16: "tacto", 29: "color", 30: "ultrasonido", 32: "giroscopio", 33: "infrarrojo",
    125: "desconocido", 127: "error de conexión",
}


class ErrorEV3(RuntimeError):
    """El EV3 recibió el comando pero respondió con error."""


def _ready_si(puerto: int, modo: int, destino: int) -> bytes:
    # tipo 0 = no cambiar el tipo; 1 valor; resultado como número decimal
    return (bytes([opINPUT_DEVICE, READY_SI]) + LCX(0) + LCX(puerto) + LCX(0)
            + LCX(modo) + LCX(1) + GVX(destino))


def _flotante(datos: bytes, pos: int) -> float | None:
    v = struct.unpack_from("<f", datos, pos)[0]
    return None if math.isnan(v) else v


def _texto(datos: bytes) -> str:
    return datos.split(b"\x00", 1)[0].decode("latin-1")


class EV3:
    def __init__(self, transporte, timeout_s: float = 3.0) -> None:
        self._t = transporte
        self._timeout = timeout_s
        self._contador = 0
        self._candado = threading.Lock()

    # --- Comunicación ---------------------------------------------------------

    def enviar(self, ops: bytes, global_mem: int = 0, respuesta: bool = True) -> bytes:
        """Envía operaciones y devuelve las variables globales de la respuesta."""
        with self._candado:
            self._contador = (self._contador + 1) & 0xFFFF
            esperado = self._contador
            self._t.enviar(comando(ops, esperado, global_mem, respuesta=respuesta))
            if not respuesta:
                return b""
            limite = time.monotonic() + self._timeout
            while True:
                restante = limite - time.monotonic()
                if restante <= 0:
                    raise TimeoutError("El EV3 no respondió a tiempo")
                contador, tipo, carga = leer_respuesta(self._t.recibir(restante))
                if contador != esperado:
                    continue  # respuesta vieja de un comando anterior
                if tipo == RESPUESTA_ERROR:
                    raise ErrorEV3("El EV3 rechazó el comando")
                return carga

    def cerrar(self) -> None:
        self._t.cerrar()

    # --- Información ----------------------------------------------------------

    def nombre(self) -> str:
        return _texto(self.enviar(bytes([opCOM_GET, GET_BRICKNAME]) + LCX(32) + GVX(0), 32))

    def firmware(self) -> str:
        return _texto(self.enviar(bytes([opUI_READ, GET_FW_VERS]) + LCX(16) + GVX(0), 16))

    def bateria(self) -> tuple[float, int]:
        """(voltios, porcentaje)"""
        ops = bytes([opUI_READ, GET_VBATT]) + GVX(0) + bytes([opUI_READ, GET_LBATT]) + GVX(4)
        r = self.enviar(ops, 5)
        return struct.unpack_from("<f", r, 0)[0], r[4]

    def escanear(self) -> dict[str, int]:
        """Qué hay conectado en cada puerto: {"1": tipo, ..., "A": tipo, ...}."""
        nombres = list(PUERTOS_ENTRADA) + list(_ENTRADA_DE_MOTOR)
        numeros = list(PUERTOS_ENTRADA.values()) + list(_ENTRADA_DE_MOTOR.values())
        ops = b"".join(
            bytes([opINPUT_DEVICE, GET_TYPEMODE]) + LCX(0) + LCX(n) + GVX(2 * i) + GVX(2 * i + 1)
            for i, n in enumerate(numeros))
        r = self.enviar(ops, 2 * len(numeros))
        return {nombre: r[2 * i] for i, nombre in enumerate(nombres)}

    # --- Sensores -------------------------------------------------------------

    def leer(self, lecturas: list[tuple[int, int]]) -> list[float | None]:
        """Lee varios sensores en un solo viaje. lecturas = [(puerto 0-3, modo), ...]"""
        if not lecturas:
            return []
        # Los valores de 4 bytes van en posiciones múltiplo de 4.
        ops = b"".join(_ready_si(p, m, 4 * i) for i, (p, m) in enumerate(lecturas))
        r = self.enviar(ops, 4 * len(lecturas))
        return [_flotante(r, 4 * i) for i in range(len(lecturas))]

    def estado_movimiento(self, motores: int, lecturas: list[tuple[int, int]]
                          ) -> tuple[bool, list[float | None]]:
        """(¿los motores siguen moviéndose?, lecturas de sensores) en un solo viaje."""
        n = len(lecturas)
        ops = b"".join(_ready_si(p, m, 4 * i) for i, (p, m) in enumerate(lecturas))
        ops += bytes([opOUTPUT_TEST]) + LCX(0) + LCX(motores) + GVX(4 * n)
        r = self.enviar(ops, 4 * n + 1)
        return r[4 * n] != 0, [_flotante(r, 4 * i) for i in range(n)]

    # --- Motores --------------------------------------------------------------

    def mover_sync(self, motores: int, velocidad: int, giro: int, pasos: int,
                   frenar: bool = True) -> None:
        """Mueve dos motores sincronizados.

        velocidad -100..100; giro -200..200 (0 = recto, ±200 = sobre su eje);
        pasos = grados que gira el motor más rápido.
        """
        ops = (bytes([opOUTPUT_STEP_SYNC]) + LCX(0) + LCX(motores) + LCX(velocidad)
               + LCX(giro) + LCX(pasos) + LCX(1 if frenar else 0))
        self.enviar(ops)

    def reset_tacho(self, motores: int) -> None:
        self.enviar(bytes([opOUTPUT_CLR_COUNT]) + LCX(0) + LCX(motores))

    def tachos(self, *indices: int) -> tuple[int, ...]:
        """Grados girados por cada motor (índices 0-3 = A-D)."""
        ops = b"".join(bytes([opOUTPUT_GET_COUNT]) + LCX(0) + LCX(i) + GVX(4 * k)
                       for k, i in enumerate(indices))
        r = self.enviar(ops, 4 * len(indices))
        return tuple(struct.unpack_from("<i", r, 4 * k)[0] for k in range(len(indices)))

    def detener(self, motores: int = TODOS_LOS_MOTORES, frenar: bool = True) -> None:
        self.enviar(bytes([opOUTPUT_STOP]) + LCX(0) + LCX(motores) + LCX(1 if frenar else 0))

    # --- Sonido, luz y pantalla -----------------------------------------------

    def tono(self, frecuencia: int, ms: int, volumen: int = 50) -> None:
        self.enviar(bytes([opSOUND, TONE]) + LCX(volumen) + LCX(frecuencia) + LCX(ms))

    def led(self, patron: int) -> None:
        """0 apagado, 1 verde, 2 rojo, 3 naranja, 4-6 lo mismo parpadeando."""
        self.enviar(bytes([opUI_WRITE, LED]) + LCX(patron))

    def dibujar(self, ops: bytes) -> None:
        self.enviar(ops)

    def limpiar_pantalla(self) -> None:
        self.enviar(bytes([opUI_DRAW, FILLWINDOW]) + LCX(0) + LCX(0) + LCX(0))
