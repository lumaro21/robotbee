"""Decide si una frase va dirigida al robot.

Le hablas al robot si:
- dices su nombre al principio ("Hey RobotBee, ¿qué ves?"),
- acabas de conversar con él (ventana de conversación abierta), o
- tocaste su cara en el iPhone justo antes de hablar.
"""
from __future__ import annotations

import re
import time
import unicodedata
from difflib import SequenceMatcher

PALABRAS_DE_PARADA = {"para", "parate", "detente", "alto", "stop", "frena", "quieto", "quieta"}
# Palabras que pueden acompañar una orden de parar sin cambiar su sentido ("¡alto ahí!").
# Cualquier otra palabra la descarta: "para ti" o "para siempre" (letras de canciones) no frenan.
ACOMPANANTES = {"ya", "ahi", "ahora", "porfa", "por", "favor", "hey", "oye", "ey", "todo"}


def normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", sin_tildes.lower()).strip()


def es_orden_de_parar(texto: str) -> bool:
    """Frases que son solo una orden, como "¡para!" o "alto ahí": se detiene sin pensar."""
    palabras = set(normalizar(texto).split())
    return (bool(PALABRAS_DE_PARADA & palabras)
            and palabras <= PALABRAS_DE_PARADA | ACOMPANANTES)


class Activacion:
    def __init__(self, nombre: str, ventana_s: float = 20.0) -> None:
        self.nombre = normalizar(nombre).split()
        self.ventana_s = ventana_s
        self._abierta_hasta = 0.0

    def abrir(self, segundos: float | None = None, ahora: float | None = None) -> None:
        ahora = time.monotonic() if ahora is None else ahora
        self._abierta_hasta = ahora + (self.ventana_s if segundos is None else segundos)

    def cerrar(self) -> None:
        self._abierta_hasta = 0.0

    @staticmethod
    def _sonido(palabra: str) -> str:
        """Cómo suena en español: v = b, sin h, "Bee" = "bi"."""
        s = palabra.replace("v", "b").replace("h", "").replace("ee", "i").replace("y", "i")
        return re.sub(r"(ie|e)$", "i", s) if len(s) > 4 else s

    def _se_parece(self, candidato: str, objetivo: str) -> bool:
        """Whisper no siempre escribe bien el nombre ("Robald" por "Robot")."""
        parecido = SequenceMatcher(None, candidato, objetivo).ratio()
        if parecido >= 0.75:
            return True
        # mismo comienzo, casi el mismo largo y algo de parecido ("robald" sí, "robaste" no)
        return (len(objetivo) >= 4 and candidato[:3] == objetivo[:3]
                and abs(len(candidato) - len(objetivo)) <= 1 and parecido >= 0.5)

    def _quitar_nombre(self, texto: str) -> str | None:
        """Si el nombre está en las primeras palabras, devuelve lo que viene después.

        Whisper puede partir el nombre en varias palabras ("RobotBee" -> "Robot B" o
        "Robot Bee"), así que se comparan grupos de 1 a 3 palabras pegadas.
        """
        if not self.nombre:
            return None
        originales = texto.split()
        palabras = [normalizar(p) for p in originales]
        objetivo = self._sonido("".join(self.nombre))
        for inicio in range(min(4, len(palabras))):
            mejor = None  # (parecido, cuántas palabras)
            for largo in (1, 2, 3):
                if inicio + largo > len(palabras):
                    break
                candidato = self._sonido("".join(palabras[inicio:inicio + largo]))
                if self._se_parece(candidato, objetivo):
                    parecido = SequenceMatcher(None, candidato, objetivo).ratio()
                    if mejor is None or parecido > mejor[0]:
                        mejor = (parecido, largo)
            if mejor is not None:
                return " ".join(originales[inicio + mejor[1]:]).lstrip(" ,.;:").strip()
        return None

    def revisar(self, texto: str, forzado: bool = False, ahora: float | None = None) -> str | None:
        """Devuelve el pedido (sin el nombre) si va dirigido al robot; si no, None."""
        ahora = time.monotonic() if ahora is None else ahora
        pedido = self._quitar_nombre(texto)
        if pedido is not None:
            self.via = "nombre"
            return pedido
        if forzado:
            self.via = "forzado"  # tocó la cara, o lo interrumpió mientras hablaba
            return texto.strip()
        if ahora < self._abierta_hasta:
            self.via = "ventana"  # sin el nombre, en plena conversación
            return texto.strip()
        self.via = None
        return None

    via: str | None = None  # cómo llegó el último pedido: "nombre", "forzado" o "ventana"
