"""La última foto que Claude miró, para poder enviarla por correo o WhatsApp.

Solo se envía una foto que Claude vio con mirar() y describió en voz alta: nunca una tomada
después sin que la persona sepa qué contiene. Para WhatsApp hace falta un archivo, así que
se guardan las últimas en datos/fotos (y las más viejas se borran).
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path

from robot.config import RAIZ

CARPETA = RAIZ / "datos" / "fotos"
VIGENCIA_S = 600  # una foto mirada hace más de 10 minutos ya no se envía
GUARDAR = 10


class ErrorFoto(Exception):
    """No hay una foto reciente que enviar. El mensaje explica qué hacer."""


class Fotos:
    def __init__(self, carpeta: Path = CARPETA, reloj=time.monotonic) -> None:
        self.carpeta = Path(carpeta)
        self._reloj = reloj
        self._ultima: tuple[bytes, float] | None = None
        self._candado = threading.Lock()

    def recordar(self, jpeg: bytes) -> None:
        """La llama mirar(): esta es la foto que Claude acaba de ver."""
        with self._candado:
            self._ultima = (jpeg, self._reloj())

    def ultima(self) -> bytes:
        with self._candado:
            if self._ultima is None:
                raise ErrorFoto("Todavía no has mirado: usa mirar() primero, describe lo que se "
                                "ve y después prepara el envío.")
            jpeg, hora = self._ultima
        minutos = (self._reloj() - hora) / 60
        if minutos * 60 > VIGENCIA_S:
            raise ErrorFoto(f"La última foto que miraste es de hace {minutos:.0f} minutos: vuelve "
                            "a mirar() para enviar una actual.")
        return jpeg

    def a_archivo(self, jpeg: bytes) -> Path:
        """Guarda la foto en datos/fotos y borra las más viejas."""
        self.carpeta.mkdir(parents=True, exist_ok=True)
        ruta = self.carpeta / f"foto_{datetime.now():%Y%m%d_%H%M%S_%f}.jpg"
        ruta.write_bytes(jpeg)
        for vieja in sorted(self.carpeta.glob("foto_*.jpg"))[:-GUARDAR]:
            try:
                vieja.unlink()
            except OSError:
                pass
        return ruta


def foto_posada(celular, aviso: str = "", espera_s: float = 10.0) -> bytes:
    """Foto con conteo: "¡Mira a la cámara! Tres... dos... uno..." y la toma justo cuando dice
    "¡Whiskey!", con un destello en la pantalla. Antes revisa que la cámara esté encendida."""
    from robot import frases
    celular.ultima_foto()  # si está en pausa o desconectada, lo dice antes de empezar a contar
    celular.emocion = "feliz"
    celular.decir(aviso or frases.elegir("foto_aviso"))
    conteo = celular.decir(frases.elegir("foto_conteo"))
    celular.decir(frases.elegir("foto_disparo"))
    inicio = time.monotonic()
    a_tiempo = celular.esperar_dicho(conteo, espera_s)  # el iPhone avisa cuando terminó de contar
    foto = celular.foto_nueva()
    celular.destello()
    print(f"[{datetime.now():%H:%M:%S}] Foto con conteo: "
          + (f"el iPhone terminó de contar en {time.monotonic() - inicio:.1f} s" if a_tiempo
             else f"el iPhone no avisó en {espera_s:.0f} s (¿página sin recargar?)"), flush=True)
    return foto
