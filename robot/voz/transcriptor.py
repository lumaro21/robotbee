"""Convierte voz en texto con Whisper, en este mismo PC (gratis y sin mandar audio a internet)."""
from __future__ import annotations

import io
import os
import re
import threading
import time
import wave
from pathlib import Path

import numpy as np

from robot.config import RAIZ

CARPETA_MODELOS = RAIZ / "datos" / "modelos"
FRECUENCIA = 16000

# Frases que Whisper "inventa" cuando oye ruido o silencio.
ALUCINACIONES = (
    "subtitulos realizados por", "subtítulos realizados por", "amara.org", "gracias por ver",
    "suscribete", "suscríbete", "gracias por su atencion", "gracias por su atención",
    "[musica]", "[música]", "(musica)", "(música)", "♪",
)


def leer_wav(datos: bytes) -> np.ndarray:
    """WAV (PCM 16 bits, mono) -> muestras float32 a 16 kHz."""
    with wave.open(io.BytesIO(datos)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("El audio debe ser PCM de 16 bits")
        canales, frecuencia = w.getnchannels(), w.getframerate()
        crudo = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
    if canales > 1:
        crudo = crudo.reshape(-1, canales).mean(axis=1)
    if frecuencia != FRECUENCIA and len(crudo):
        n = int(len(crudo) * FRECUENCIA / frecuencia)
        crudo = np.interp(np.linspace(0, len(crudo) - 1, n), np.arange(len(crudo)), crudo)
    return crudo.astype(np.float32)


def _comparable(frase: str) -> str:
    return re.sub(r"[^\w]+", " ", frase.lower()).strip()


def limpiar_repeticiones(texto: str) -> str:
    """Whisper a veces repite una frase en bucle: "¿Qué ves? ¿Qué ves? ¿Qué ves?"."""
    frases = re.findall(r"[^.!?]+[.!?]*", texto)
    salida: list[str] = []
    for frase in frases:
        if salida and _comparable(frase) == _comparable(salida[-1]):
            continue
        salida.append(frase)
    texto = "".join(salida)
    # una palabra repetida más de dos veces seguidas
    return re.sub(r"\b(\w+)(?:\s+\1\b){2,}", r"\1", texto, flags=re.IGNORECASE).strip()


def es_alucinacion(texto: str) -> bool:
    t = texto.lower().strip()
    if not re.search(r"\w", t):
        return True
    return len(t.split()) <= 8 and any(frase in t for frase in ALUCINACIONES)


def _librerias_nvidia() -> None:
    """Para la tarjeta gráfica: deja que Windows encuentre cuBLAS y cuDNN (paquetes nvidia-*)."""
    try:
        import nvidia
    except ImportError:
        return
    for base in getattr(nvidia, "__path__", []):
        for carpeta in Path(base).glob("*/bin"):
            ruta = str(carpeta)
            if ruta not in os.environ.get("PATH", ""):
                os.environ["PATH"] = ruta + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(ruta)
                except OSError:
                    pass


class Transcriptor:
    def __init__(self, modelo: str = "small", pista: str = "", dispositivo: str = "auto") -> None:
        self.nombre_modelo = modelo
        # Ojo: una frase de contexto se "filtra" cuando hay ruido (Whisper la escribe aunque
        # nadie la haya dicho). Por eso el robot no usa ninguna; el nombre se reconoce con
        # tolerancia en activacion.py.
        self.pista = pista
        self.dispositivo = dispositivo  # "auto" (tarjeta gráfica si se puede), "cuda" o "cpu"
        self.motivo_cpu = ""  # por qué no usa la tarjeta gráfica, si no la usa
        self._modelo = None
        self._candado = threading.Lock()

    def cargar(self) -> float:
        """Carga el modelo (la primera vez lo descarga). Devuelve los segundos que tardó."""
        inicio = time.monotonic()
        with self._candado:
            if self._modelo is None:
                self._modelo = self._crear_modelo()
        return time.monotonic() - inicio

    def _crear_modelo(self):
        from faster_whisper import WhisperModel
        CARPETA_MODELOS.mkdir(parents=True, exist_ok=True)
        if self.dispositivo in ("auto", "cuda"):
            try:
                _librerias_nvidia()
                modelo = WhisperModel(self.nombre_modelo, device="cuda", compute_type="int8",
                                      download_root=str(CARPETA_MODELOS))
                # Las librerías de la tarjeta se cargan al transcribir: se prueba de una vez.
                segmentos, _ = modelo.transcribe(np.zeros(FRECUENCIA, dtype=np.float32),
                                                 language="es", beam_size=1)
                list(segmentos)
                self.dispositivo = "cuda"
                return modelo
            except Exception as e:  # sin tarjeta o sin librerías: el procesador de siempre
                self.motivo_cpu = f"{type(e).__name__}: {e}"[:160]
        self.dispositivo = "cpu"
        return WhisperModel(self.nombre_modelo, device="cpu", compute_type="int8",
                            download_root=str(CARPETA_MODELOS))

    def transcribir(self, wav: bytes) -> str:
        audio = leer_wav(wav)
        if len(audio) < FRECUENCIA * 0.3:
            return ""
        self.cargar()
        with self._candado:
            # vad_filter: Whisper salta las partes sin voz (ruido de fondo) antes de transcribir.
            # temperature=0: un solo intento; con ruido, los reintentos lo vuelven muy lento.
            segmentos, _ = self._modelo.transcribe(
                audio, language="es", beam_size=1, condition_on_previous_text=False,
                initial_prompt=self.pista or None, vad_filter=True, temperature=0.0)
            # El ruido ya lo quitó vad_filter. Un dictado difícil (una dirección de correo,
            # un nombre raro) sale con poca confianza (~ -1.1), pero es voz real: no se bota.
            partes = [s.text for s in segmentos
                      if s.no_speech_prob < 0.6 and s.avg_logprob > -1.5]
        texto = limpiar_repeticiones(" ".join(p.strip() for p in partes))
        if self.pista and _comparable(texto) == _comparable(self.pista):
            return ""  # la frase de contexto "filtrada" en el ruido
        return "" if es_alucinacion(texto) else texto
