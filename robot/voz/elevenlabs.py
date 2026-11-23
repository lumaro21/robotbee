"""Voz de ElevenLabs (en la nube): la más humana. Con respaldo automático a la voz del PC.

- La clave va en datos/clave_elevenlabs.txt (o en la variable ELEVENLABS_API_KEY).
- Las voces de tu cuenta de ElevenLabs aparecen en el engranaje del iPhone, junto a las del
  PC ("ElevenLabs · Nombre"). Ahí se elige a mano.
- Si se acaban los créditos (o la clave deja de servir), cambia sola a la voz de respaldo
  (Daniela) y lo anota; cada hora vuelve a probar, por si ya hay créditos.
- Las frases ya dichas se guardan en datos/voces_elevenlabs/: repetirlas no gasta créditos.
- Lo que se manda a ElevenLabs es solo el texto que dice el robot.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

from robot.config import RAIZ
from robot.voz.voz_natural import ErrorVoz

ARCHIVO_CLAVE = RAIZ / "datos" / "clave_elevenlabs.txt"
CARPETA_GUARDADAS = RAIZ / "datos" / "voces_elevenlabs"
API = "https://api.elevenlabs.io/v1"
MUESTREO = 22050  # el audio llega como PCM de 16 bits a 22,05 kHz y se envuelve en WAV
PREFIJO = "eleven:"
REINTENTAR_S = 3600  # sin créditos: cada hora vuelve a probar
MAX_GUARDADAS = 400


class SinCreditos(ErrorVoz):
    """ElevenLabs no va a responder hasta que haya créditos o una clave buena."""


def leer_clave() -> str | None:
    if os.environ.get("ELEVENLABS_API_KEY"):
        return os.environ["ELEVENLABS_API_KEY"].strip()
    if ARCHIVO_CLAVE.exists():
        clave = ARCHIVO_CLAVE.read_text(encoding="utf-8-sig").strip().strip('"').strip()
        return clave or None
    return None


def _falta_permiso(motivo: str, mensaje: str) -> bool:
    return motivo == "missing_permissions" or "missing the permission" in mensaje.lower()


def a_wav(pcm: bytes, muestreo: int = MUESTREO) -> bytes:
    salida = io.BytesIO()
    with wave.open(salida, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(muestreo)
        w.writeframes(pcm)
    return salida.getvalue()


class ElevenLabs:
    """Lo mínimo de la API: listar tus voces y convertir texto en voz."""

    def __init__(self, clave: str, modelo: str = "eleven_flash_v2_5", pedir=None) -> None:
        self.clave = clave
        self.modelo = modelo
        self._pedir = pedir or self._pedir_http

    def _pedir_http(self, metodo: str, ruta: str, datos: dict | None = None,
                    timeout_s: float = 20) -> tuple[int, bytes]:
        cuerpo = json.dumps(datos).encode("utf-8") if datos is not None else None
        pedido = urllib.request.Request(API + ruta, data=cuerpo, method=metodo, headers={
            "xi-api-key": self.clave, "Content-Type": "application/json",
            "Accept": "application/json" if metodo == "GET" else "audio/*"})
        try:
            with urllib.request.urlopen(pedido, timeout=timeout_s) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise ErrorVoz(f"No pude hablar con ElevenLabs: {e}") from e

    @staticmethod
    def _detalle(cuerpo: bytes) -> tuple[str, str]:
        try:
            d = json.loads(cuerpo.decode("utf-8")).get("detail", {})
        except (ValueError, AttributeError):
            return "", cuerpo[:200].decode("utf-8", "replace")
        if isinstance(d, dict):
            return str(d.get("status", "")), str(d.get("message", ""))
        return "", str(d)

    def voces(self) -> list[dict]:
        """Las voces de tu cuenta: [{"id": "...", "nombre": "..."}]."""
        estado, cuerpo = self._pedir("GET", "/voices")
        if estado != 200:
            motivo, mensaje = self._detalle(cuerpo)
            if _falta_permiso(motivo, mensaje):
                # La clave sirve para hablar, solo no puede listar: no es para apagar ElevenLabs
                raise ErrorVoz("la clave no tiene el permiso Voices: Read, así que no veo tus "
                               "voces. Dale ese permiso en ElevenLabs o pon voz_id en "
                               "[elevenlabs] de robot.toml.")
            if estado in (401, 403):
                raise SinCreditos(f"ElevenLabs no aceptó la clave ({mensaje or estado}).")
            raise ErrorVoz(f"ElevenLabs respondió {estado}: {mensaje}")
        voces = json.loads(cuerpo.decode("utf-8")).get("voices", [])
        return [{"id": v["voice_id"], "nombre": v.get("name", v["voice_id"])} for v in voces]

    def hablar(self, texto: str, voz_id: str) -> bytes:
        """Texto -> WAV."""
        estado, cuerpo = self._pedir(
            "POST", f"/text-to-speech/{voz_id}?output_format=pcm_{MUESTREO}",
            {"text": texto, "model_id": self.modelo})
        if estado == 200:
            return a_wav(cuerpo)
        motivo, mensaje = self._detalle(cuerpo)
        if motivo in ("quota_exceeded", "insufficient_credits") or estado == 402:
            raise SinCreditos("Se acabaron los créditos de ElevenLabs.")
        if _falta_permiso(motivo, mensaje):
            raise SinCreditos("la clave no tiene el permiso Text to Speech: dáselo en ElevenLabs.")
        if estado in (401, 403):
            raise SinCreditos(f"ElevenLabs no aceptó la clave ({motivo or mensaje or estado}).")
        raise ErrorVoz(f"ElevenLabs respondió {estado}: {motivo or mensaje}")


class VocesMixtas:
    """Las voces del PC (Piper) más las de ElevenLabs, con el mismo uso que VocesPC.

    disponibles() las lista todas; sintetizar(texto, voz) usa ElevenLabs si la voz es
    "eleven:<id>" y, si no hay créditos, la de respaldo (si cambiar_solo)."""

    def __init__(self, piper, eleven: ElevenLabs | None = None, respaldo: str = "daniela",
                 cambiar_solo: bool = True, registro=print, carpeta: Path = CARPETA_GUARDADAS,
                 reloj=time.monotonic, voces_extra: list[dict] | None = None) -> None:
        self.piper = piper
        self.eleven = eleven
        self.respaldo = respaldo
        self.cambiar_solo = cambiar_solo
        self.registro = registro
        self.carpeta = Path(carpeta)
        self._reloj = reloj
        # Las voces puestas a mano en robot.toml (voz_id) siempre están, aunque no se pueda listar
        self._voces_extra = [v for v in (voces_extra or []) if v.get("id")]
        self._voces_eleven: list[dict] = list(self._voces_extra)
        self.agotada_desde: float | None = None  # sin créditos desde cuándo (None = va bien)
        self.motivo = ""
        self._candado = threading.Lock()

    # --- Qué voces hay ------------------------------------------------------------

    def cargar_voces(self) -> list[dict]:
        """Pide a ElevenLabs las voces de la cuenta (una vez, al arrancar)."""
        if self.eleven is None:
            return []
        try:
            de_la_cuenta = self.eleven.voces()
            ids = {v["id"] for v in de_la_cuenta}
            self._voces_eleven = [v for v in self._voces_extra if v["id"] not in ids] + de_la_cuenta
        except SinCreditos as e:
            self._agotar(str(e))
        except ErrorVoz as e:
            self.registro(f"ElevenLabs: no pude ver tus voces ({e}).")
        return self._voces_eleven

    def disponibles(self) -> list[dict]:
        propias = self.piper.disponibles() if self.piper is not None else []
        nube = [{"id": PREFIJO + v["id"], "nombre": f"ElevenLabs · {v['nombre']}"}
                for v in self._voces_eleven]
        return nube + propias

    def precargar(self, voz: str) -> None:
        if self.piper is not None:
            self.piper.precargar(self.respaldo if voz.startswith(PREFIJO) else voz)

    def estado(self) -> dict:
        return {"elevenlabs": self.eleven is not None,
                "voces": len(self._voces_eleven),
                "sin_creditos": self.agotada_desde is not None,
                "motivo": self.motivo, "respaldo": self.respaldo,
                "cambiar_solo": self.cambiar_solo}

    # --- Hablar ---------------------------------------------------------------------

    def _agotar(self, motivo: str) -> None:
        with self._candado:
            ya = self.agotada_desde is not None
            self.agotada_desde, self.motivo = self._reloj(), motivo
        if not ya:
            self.registro(f"ElevenLabs: {motivo} "
                          + (f"Sigo con la voz {self.respaldo}." if self.cambiar_solo
                             else "Cambia de voz en el engranaje del iPhone."))

    def _puede_probar(self) -> bool:
        return (self.agotada_desde is None
                or self._reloj() - self.agotada_desde >= REINTENTAR_S)

    def _archivo(self, voz: str, texto: str) -> Path:
        h = hashlib.sha1(f"{voz}|{self.eleven.modelo}|{texto}".encode("utf-8")).hexdigest()
        return self.carpeta / f"{h}.wav"

    def sintetizar(self, texto: str, voz: str) -> bytes:
        if not voz.startswith(PREFIJO):
            return self.piper.sintetizar(texto, voz)
        texto = " ".join(texto.split())
        if not texto:
            raise ErrorVoz("No hay nada que decir.")
        if self.eleven is None:
            return self._respaldar(texto, "no hay clave de ElevenLabs")
        archivo = self._archivo(voz, texto)
        if archivo.exists():  # ya dicha antes: no gasta créditos
            try:
                return archivo.read_bytes()
            except OSError:
                pass
        if not self._puede_probar():
            return self._respaldar(texto, self.motivo)
        try:
            audio = self.eleven.hablar(texto, voz[len(PREFIJO):])
        except SinCreditos as e:
            self._agotar(str(e))
            return self._respaldar(texto, str(e))
        except ErrorVoz as e:  # algo pasajero (internet, demasiados pedidos): solo esta frase
            self.registro(f"ElevenLabs: {e}")
            return self._respaldar(texto, str(e))
        if self.agotada_desde is not None:
            self.agotada_desde, self.motivo = None, ""
            self.registro("ElevenLabs: volvió a funcionar.")
        self._guardar(archivo, audio)
        return audio

    def _respaldar(self, texto: str, motivo: str) -> bytes:
        if not self.cambiar_solo or self.piper is None:
            raise ErrorVoz(f"ElevenLabs no disponible: {motivo}")
        return self.piper.sintetizar(texto, self.respaldo)

    def _guardar(self, archivo: Path, audio: bytes) -> None:
        try:
            self.carpeta.mkdir(parents=True, exist_ok=True)
            archivo.write_bytes(audio)
            guardadas = sorted(self.carpeta.glob("*.wav"), key=lambda p: p.stat().st_mtime)
            for viejo in guardadas[:-MAX_GUARDADAS]:
                viejo.unlink(missing_ok=True)
        except OSError:
            pass
