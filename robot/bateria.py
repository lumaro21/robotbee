"""Vigila la batería del cuerpo y avisa por voz antes de que se apague a mitad de camino.

Cada par de minutos lee los sensores. Avisa una vez al bajar del 20 % y otra al bajar del
10 %; si la batería vuelve a subir (cambiaste las pilas), vuelve a vigilar desde cero.
También guarda la última lectura, para el panel.
"""
from __future__ import annotations

import threading
import time

UMBRALES = (20, 10)
MARGEN_RECARGA = 5  # si sube esto por encima del umbral, se considera recargada


class AvisoBateria:
    def __init__(self, cuerpo, decir, registro=print, cada_s: float = 120,
                 umbrales=UMBRALES, reloj=time.monotonic) -> None:
        # Se leen los sensores del cuerpo de verdad (sin el mapa): la lectura de la batería
        # no debe enseñarle nada al mapa con una posición vieja.
        self.cuerpo = getattr(cuerpo, "_cuerpo", cuerpo)
        self.decir = decir
        self.registro = registro
        self.cada_s = cada_s
        self.umbrales = tuple(sorted(umbrales, reverse=True))
        self._reloj = reloj
        self._avisados: set[int] = set()
        self.ultima: dict = {}  # la última lectura de los sensores
        self.ultima_hora = 0.0
        self.error = ""
        self._parar = threading.Event()

    def revisar(self) -> None:
        try:
            sensores = self.cuerpo.sensores()
        except Exception as e:  # el cuerpo no responde: no es asunto de este aviso
            self.error = str(e)
            return
        self.error = ""
        self.ultima, self.ultima_hora = sensores, self._reloj()
        pct = sensores.get("bateria_pct")
        if pct is None:
            return
        for umbral in self.umbrales:
            if pct >= umbral + MARGEN_RECARGA:
                self._avisados.discard(umbral)  # recargada: puede volver a avisar
        for umbral in reversed(self.umbrales):  # el más bajo primero: un solo aviso
            if pct < umbral and umbral not in self._avisados:
                self._avisados.update(u for u in self.umbrales if u >= umbral)
                urgente = umbral == self.umbrales[-1]
                texto = (f"Me queda muy poca batería: {pct} por ciento. Cámbiame las pilas pronto, "
                         "o me apagaré de golpe." if urgente else
                         f"Me queda poca batería: {pct} por ciento.")
                self.registro(f"Batería baja: {pct}%.")
                self.decir(texto)
                break

    def iniciar(self) -> None:
        def bucle() -> None:
            while not self._parar.is_set():
                self.revisar()
                self._parar.wait(self.cada_s)
        threading.Thread(target=bucle, name="bateria", daemon=True).start()

    def detener(self) -> None:
        self._parar.set()
