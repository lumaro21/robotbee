"""Voces naturales generadas en este PC con Piper: gratis y sin internet.

El iPhone solo reproduce el audio, por su parlante, con la boca y los subtítulos de siempre.
En los ajustes de la página (engranaje) se puede volver a la voz del iPhone cuando se quiera.
Voces en datos/modelos/voces (catálogo oficial: huggingface.co/rhasspy/piper-voices).
"""
from __future__ import annotations

import io
import threading
import wave
from collections import OrderedDict
from pathlib import Path

from robot.config import RAIZ

CARPETA = RAIZ / "datos" / "modelos" / "voces"
# id -> (archivo del modelo, nombre que se ve en los ajustes)
VOCES = {
    "daniela": ("es_AR-daniela-high", "Daniela · Argentina"),
    "claude": ("es_MX-claude-high", "Claude · México"),
}
MAX_TEXTO = 600
GUARDADAS = 64  # frases ya generadas que se reutilizan ("¿Sí? Dime.", saludos...)


class ErrorVoz(Exception):
    pass


def _cargar_piper(ruta: Path):
    from piper import PiperVoice
    return PiperVoice.load(str(ruta))


class VocesPC:
    def __init__(self, carpeta: Path = CARPETA, cargar=_cargar_piper) -> None:
        self.carpeta = Path(carpeta)
        self._cargar = cargar
        self._modelos: dict = {}
        self._guardadas: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._candado = threading.Lock()

    def disponibles(self) -> list[dict]:
        """Las voces cuyo modelo está descargado: [{"id": "daniela", "nombre": "..."}]."""
        return [{"id": vid, "nombre": nombre} for vid, (archivo, nombre) in VOCES.items()
                if (self.carpeta / f"{archivo}.onnx").exists()]

    def _modelo(self, voz: str):
        if voz not in self._modelos:
            if voz not in VOCES or not (self.carpeta / f"{VOCES[voz][0]}.onnx").exists():
                raise ErrorVoz(f"No tengo la voz {voz!r}.")
            self._modelos[voz] = self._cargar(self.carpeta / f"{VOCES[voz][0]}.onnx")
        return self._modelos[voz]

    def precargar(self, voz: str) -> None:
        """Carga el modelo en otro hilo (tarda unos segundos), para que la primera frase no espere."""
        def cargar():
            try:
                with self._candado:
                    self._modelo(voz)
            except Exception:
                pass
        threading.Thread(target=cargar, name="precargar-voz", daemon=True).start()

    def sintetizar(self, texto: str, voz: str) -> bytes:
        """Texto -> audio WAV (mono, 16 bits)."""
        texto = " ".join(texto.split())
        if not texto:
            raise ErrorVoz("No hay nada que decir.")
        if len(texto) > MAX_TEXTO:
            raise ErrorVoz(f"El texto es muy largo (máximo {MAX_TEXTO} caracteres por frase).")
        clave = (voz, texto)
        with self._candado:
            if clave in self._guardadas:
                self._guardadas.move_to_end(clave)
                return self._guardadas[clave]
            modelo = self._modelo(voz)
            salida = io.BytesIO()
            with wave.open(salida, "wb") as w:
                modelo.synthesize_wav(texto, w)
            audio = salida.getvalue()
            self._guardadas[clave] = audio
            while len(self._guardadas) > GUARDADAS:
                self._guardadas.popitem(last=False)
            return audio
