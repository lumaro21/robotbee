"""Lo que la persona le ha dicho al robot, con la hora, para confirmar acciones delicadas.

Enviar un correo o un WhatsApp exige que lo último que dijo la persona, DESPUÉS de oírlo,
sea una confirmación: «confirmo» u «okay» (o "sí", "envíalo"...). Esto lo revisa el código,
no el modelo: así ni un error de transcripción ni un texto malicioso dentro de un correo
pueden hacer que el robot envíe algo sin que la persona lo apruebe en voz alta.

Whisper entiende mal las palabras cortas ("sí" llega como «C» o «Viola»), por eso las
palabras para confirmar son «confirmo» y «okay», y se aceptan las formas en que Whisper
suele escribirlas («Confirmó», «Con firmo», «Okey», «O.K.»). Y solo cuentan si la frase es
SOLO eso: «Ok, ¿qué hora es?» no confirma nada.
"""
from __future__ import annotations

import re
import threading
import time
import unicodedata
from difflib import SequenceMatcher

PALABRAS_PARA_CONFIRMAR = "«confirmo» u «okay»"
OKAY = {"ok", "okay", "okey", "okei", "oquei", "oke", "oki", "okeyy"}
AFIRMATIVAS = {"si", "sip", "dale", "envialo", "enviala", "envia", "enviar", "mandalo",
               "mandala", "manda", "confirmo", "confirmado", "claro", "hazlo", "listo",
               "correcto", "perfecto", "adelante", "exacto", "obvio", "vale"} | OKAY
# Palabras que pueden acompañar la confirmación sin cambiarla ("sí, por favor, envíalo ya")
RELLENO = {"que", "por", "favor", "porfa", "ya", "pues", "bueno", "entonces", "eh", "ah", "mm",
           "este", "y", "lo", "la", "el", "los", "las", "un", "una", "todo", "todos", "asi",
           "esta", "bien", "va", "de", "vez", "hey", "oye", "ey", "robot", "robotbee", "bee",
           "correo", "mensaje", "whatsapp", "foto", "eso", "ese", "esa", "me", "te"}
NEGATIVAS = {"no", "nop", "nunca", "espera", "cancela", "cancelar", "cancelalo", "para",
             "detente", "cambia", "cambialo", "corrige"}


def _palabras(texto: str) -> list[str]:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z ]+", " ", sin_tildes.lower()).split()


def es_negativo(texto: str) -> bool:
    palabras = _palabras(texto)
    return bool(palabras) and bool(NEGATIVAS & set(palabras[:3]))


def _parece_confirmo(palabra: str) -> bool:
    """«confirmo» y cómo suele escribirlo Whisper: confirmó, confirma, comfirmo, conforme..."""
    return len(palabra) >= 5 and SequenceMatcher(None, palabra, "confirmo").ratio() >= 0.75


def _confirma(palabra: str) -> bool:
    return palabra in AFIRMATIVAS or _parece_confirmo(palabra)


def es_afirmativo(texto: str) -> bool:
    """True si la frase es SOLO una confirmación ("Confirmo.", "Okay", "Sí, envíalo")."""
    palabras = _palabras(texto)
    if not palabras or len(palabras) > 8 or es_negativo(texto):
        return False
    confirmaciones, i = 0, 0
    while i < len(palabras):
        unida = "".join(palabras[i:i + 2])  # «con firmo», «o k»
        if i + 1 < len(palabras) and not _confirma(palabras[i]) and _confirma(unida):
            confirmaciones, i = confirmaciones + 1, i + 2
            continue
        if _confirma(palabras[i]):
            confirmaciones += 1
        elif palabras[i] not in RELLENO:
            return False  # dijo algo más: no es una confirmación
        i += 1
    return confirmaciones > 0


VIGENCIA_S = 300  # un borrador sin confirmar vence a los 5 minutos


class SinConfirmar(Exception):
    """El envío no tiene el "sí" de la persona. El mensaje explica qué hacer."""


class PendienteDeConfirmar:
    """Un envío (correo, WhatsApp...) que solo sale con un "sí" dicho después de prepararlo."""

    def __init__(self, que: str) -> None:
        self.que = que  # "correo", "mensaje de WhatsApp"
        self._datos: dict | None = None
        self._hora = 0.0

    def preparar(self, datos: dict) -> None:
        self._datos, self._hora = dict(datos), time.monotonic()

    def tomar(self, conversacion: "Conversacion") -> dict:
        """Devuelve lo preparado si la persona confirmó; si no, lanza SinConfirmar."""
        if self._datos is None:
            raise SinConfirmar(f"No hay ningún {self.que} preparado.")
        if time.monotonic() - self._hora > VIGENCIA_S:
            self._datos = None
            raise SinConfirmar(f"El {self.que} preparado venció (más de 5 minutos). "
                               "Prepáralo de nuevo.")
        # Vale lo ÚLTIMO que dijo la persona después de preparar el envío.
        respuesta = conversacion.ultima_desde(self._hora)
        if respuesta is None:
            raise SinConfirmar("La persona todavía no ha confirmado. Léeselo y pídele que diga "
                               f"{PALABRAS_PARA_CONFIRMAR} para enviarlo; no lo envíes antes.")
        if es_negativo(respuesta):
            self._datos = None
            raise SinConfirmar(f"La persona no confirmó: dijo «{respuesta}». Se canceló y no se "
                               "envió nada.")
        if not es_afirmativo(respuesta):
            raise SinConfirmar(f"Lo último que dijo la persona («{respuesta}») no es una "
                               f"confirmación. El {self.que} sigue preparado: pídele que diga "
                               f"{PALABRAS_PARA_CONFIRMAR} para enviarlo, y espera.")
        datos, self._datos = self._datos, None
        return datos


class Conversacion:
    def __init__(self) -> None:
        self._mensajes: list[tuple[float, str]] = []
        self._candado = threading.Lock()

    def registrar(self, texto: str, hora: float | None = None) -> None:
        with self._candado:
            self._mensajes.append((time.monotonic() if hora is None else hora, texto))
            self._mensajes = self._mensajes[-50:]

    def respuesta_desde(self, hora: float) -> str | None:
        """La primera frase que dijo la persona después de ese momento."""
        with self._candado:
            for momento, texto in self._mensajes:
                if momento > hora:
                    return texto
        return None

    def ultima_desde(self, hora: float) -> str | None:
        """La frase más reciente que dijo la persona después de ese momento."""
        with self._candado:
            for momento, texto in reversed(self._mensajes):
                if momento > hora:
                    return texto
                break
        return None
